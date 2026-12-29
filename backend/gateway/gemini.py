"""Gemini's own format, in both directions.

What has no place in it is refused, if leaving it out would change the answer. The list, and
why the thought signature travels with the tool call, are in
docs/decisions/0015-gemini-translation.md.
"""

import json
import time
from collections.abc import AsyncIterator
from uuid import uuid4

from pydantic import BaseModel, JsonValue, TypeAdapter, ValidationError

from backend.gateway.errors import Refusal
from backend.gateway.request import (
    AssistantMessage,
    ChatRequest,
    Instruction,
    RefusalPart,
    SchemaFormat,
    TextPart,
    Tool,
    ToolCall,
    ToolChoice,
    ToolMessage,
    UserMessage,
    as_json,
)
from backend.gateway.schema_size import added_by_references

# Google's own word for "this tool call has no signature":
# https://aistudio.google.com/docs/thought-signatures?generate-content=true#faqs
# (checked 2026-12-29)
NO_SIGNATURE = "skip_thought_signature_validator"
MODES = {"none": "NONE", "auto": "AUTO", "required": "ANY"}
FILTERED = "content_filter"
# A reason that is not here, such as MALFORMED_FUNCTION_CALL, means that something went wrong.
# Then the app gets an error, because the answer would only look complete.
FINISH = {
    "STOP": "stop",
    "MAX_TOKENS": "length",
    "CONTINUATION": "length",  # the most that Google writes for one request
    "SAFETY": FILTERED,
    "RECITATION": FILTERED,
    "LANGUAGE": FILTERED,
    "BLOCKLIST": FILTERED,
    "PROHIBITED_CONTENT": FILTERED,
    "SPII": FILTERED,
    "ESCALATION": FILTERED,
}
# Input tokens that we reserve for the hidden text that Google adds when it must answer in JSON.
# In the two answers where it can be told apart from a schema, it was less than 170.
HIDDEN_FOR_JSON = 500
JSON_OBJECT = TypeAdapter(dict[str, JsonValue])


def refuse(field: str, why: str) -> Refusal:
    return Refusal(400, "invalid_request", f"{field}: {why}", param=field)


def check_supported(asked: ChatRequest) -> None:
    for field in ("logit_bias", "logprobs", "top_logprobs", "verbosity"):
        if getattr(asked, field):
            raise refuse(field, "Gemini has no such setting.")
    if asked.parallel_tool_calls is False:
        raise refuse("parallel_tool_calls", "Gemini cannot be limited to one tool call.")
    if asked.tool_choice not in (None, "none", "auto") and not asked.tools:
        raise refuse("tool_choice", "There are no tools to choose from.")
    if asked.reasoning_effort in ("none", "max"):
        raise refuse("reasoning_effort", "Gemini knows minimal, low, medium, high and xhigh.")
    if asked.seed is not None and not -(2**31) <= asked.seed < 2**31:
        raise refuse("seed", "Gemini takes only numbers of 32 bits.")
    if any(not isinstance(m, ToolMessage) and m.name for m in asked.messages):
        raise refuse("messages", "Gemini has no place for the name of a speaker.")


def text_parts(content: str | list[TextPart] | list[TextPart | RefusalPart] | None) -> list[dict]:
    if isinstance(content, list):
        return [{"text": p.text if isinstance(p, TextPart) else p.refusal} for p in content]
    return [{"text": content}] if content else []


def call_part(call: ToolCall, needs_signature: bool) -> dict:
    try:
        arguments = JSON_OBJECT.validate_json(call.function.arguments)
    except ValidationError:
        raise refuse("messages", "The arguments of a tool call are not a JSON object.") from None
    function = {"id": call.id, "name": call.function.name, "args": arguments}
    part: dict = {"functionCall": function}
    if call.extra_content:
        part["thoughtSignature"] = call.extra_content.google.thought_signature
    elif needs_signature:
        part["thoughtSignature"] = NO_SIGNATURE
    return part


def conversation(asked: ChatRequest, model: str) -> tuple[list[dict], list[dict]]:
    """The instructions, which Gemini keeps apart, and the messages."""
    instructions: list[dict] = []
    contents: list[dict] = []
    names: dict[str, str] = {}  # an app sends only the id of a call back, Gemini wants its name
    results: list[dict] | None = None  # the results of one step belong together
    for message in asked.messages:
        if isinstance(message, ToolMessage):
            if message.tool_call_id not in names:
                raise refuse("messages", "A tool message answers a call that is not there.")
            if results is None:
                results = []
                contents.append({"role": "user", "parts": results})
            text = "".join(part["text"] for part in text_parts(message.content))
            answer = {"id": message.tool_call_id, "name": names[message.tool_call_id]}
            results.append({"functionResponse": answer | {"response": {"result": text}}})
            continue
        if isinstance(message, Instruction):
            instructions += text_parts(message.content)
            continue
        results = None
        if isinstance(message, UserMessage):
            role, parts = "user", text_parts(message.content)
        elif isinstance(message, AssistantMessage):
            role, parts = "model", text_parts(message.content) or text_parts(message.refusal)
            for number, call in enumerate(message.tool_calls or []):
                names[call.id] = call.function.name
                # Only the first call of a step has one. Models before Gemini 3 need none.
                first = number == 0 and not model.startswith("gemini-2")
                parts.append(call_part(call, needs_signature=first))
        contents.append({"role": role, "parts": parts or [{"text": ""}]})
    if not contents:
        raise refuse("messages", "Gemini needs at least one message that is not an instruction.")
    return instructions, contents


def declaration(tool: Tool) -> dict:
    function = tool.function
    # Google requires a description, OpenAI does not.
    found: dict = {"name": function.name, "description": function.description or function.name}
    if function.parameters is not None:
        found["parametersJsonSchema"] = function.parameters
    return found


def calling_mode(choice: ToolChoice) -> dict:
    if isinstance(choice, str):
        return {"mode": MODES[choice]}
    return {"mode": "ANY", "allowedFunctionNames": [choice.function.name]}


def to_gemini(asked: ChatRequest, model: str) -> bytes:
    check_supported(asked)
    instructions, contents = conversation(asked, model)
    config: dict = {
        "maxOutputTokens": asked.max_output,  # thinking counts too, so the cap holds
        "temperature": asked.temperature,
        "topP": asked.top_p,
        "seed": asked.seed,
        "presencePenalty": asked.presence_penalty,
        "frequencyPenalty": asked.frequency_penalty,
        "stopSequences": [asked.stop] if isinstance(asked.stop, str) else asked.stop,
    }
    if asked.reasoning_effort:
        config["thinkingConfig"] = {"thinkingLevel": asked.reasoning_effort}
    if asked.response_format and asked.response_format.type != "text":
        config["responseMimeType"] = "application/json"
    if isinstance(asked.response_format, SchemaFormat):
        config["responseJsonSchema"] = asked.response_format.json_schema.schema_
    body: dict = {
        "contents": contents,
        "generationConfig": {name: value for name, value in config.items() if value is not None},
        # From 2027-01-12, writing to Google's cache costs more than the input price that we
        # reserve for: https://aistudio.google.com/docs/caching?generate-content=true
        "cacheControl": {"mode": "OFF"},
    }
    if instructions:
        body["systemInstruction"] = {"parts": instructions}
    if asked.store is not None:
        body["store"] = asked.store
    if asked.tools:
        body["tools"] = [{"functionDeclarations": [declaration(tool) for tool in asked.tools]}]
        if asked.tool_choice:
            body["toolConfig"] = {"functionCallingConfig": calling_mode(asked.tool_choice)}
    return as_json(body)


def most_input(asked: ChatRequest, body: bytes) -> int:
    """One token for each byte, with the references in schemas written out, as Google does."""
    most = len(body)
    for tool in asked.tools or []:
        most += added_by_references(tool.function.parameters or {}, "tools")
    if asked.response_format and asked.response_format.type != "text":
        most += HIDDEN_FOR_JSON
    if isinstance(asked.response_format, SchemaFormat):
        schema = asked.response_format.json_schema.schema_ or {}
        most += added_by_references(schema, "response_format")
    return most


class FunctionCall(BaseModel):
    id: str | None = None
    name: str
    args: dict[str, JsonValue] = {}


class Part(BaseModel):
    text: str = ""
    thought: bool = False
    functionCall: FunctionCall | None = None
    thoughtSignature: str | None = None


class Content(BaseModel):
    parts: list[Part] = []


class Candidate(BaseModel):
    content: Content = Content()
    finishReason: str | None = None


class Feedback(BaseModel):
    blockReason: str | None = None


class Counts(BaseModel):
    promptTokenCount: int | None = None
    toolUsePromptTokenCount: int = 0
    cachedContentTokenCount: int = 0
    candidatesTokenCount: int = 0
    thoughtsTokenCount: int = 0
    totalTokenCount: int | None = None


class GeminiAnswer(BaseModel):
    """The parts we read from an answer, or from one event of a stream."""

    candidates: list[Candidate] = []
    promptFeedback: Feedback = Feedback()
    usageMetadata: Counts | None = None
    error: object = None

    @property
    def parts(self) -> list[Part]:
        return self.candidates[0].content.parts if self.candidates else []

    @property
    def text(self) -> str:
        return "".join(part.text for part in self.parts if not part.thought)

    @property
    def tool_calls(self) -> list[dict]:
        return [tool_call(p.functionCall, p.thoughtSignature) for p in self.parts if p.functionCall]

    @property
    def finish(self) -> str | None:
        if self.promptFeedback.blockReason:
            return "PROHIBITED_CONTENT"  # the question was blocked, so there is no answer
        return self.candidates[0].finishReason if self.candidates else None


def tool_call(call: FunctionCall, signature: str | None) -> dict:
    arguments = json.dumps(call.args, ensure_ascii=False)
    found: dict = {
        "id": call.id or f"call_{uuid4().hex}",
        "type": "function",
        "function": {"name": call.name, "arguments": arguments},
    }
    if signature:
        # The place that Google's own OpenAI-compatible address uses.
        found["extra_content"] = {"google": {"thought_signature": signature}}
    return found


def finish_reason(finish: str | None, called: bool) -> str | None:
    """OpenAI's word for it, or None if the answer is not complete."""
    reason = FINISH.get(finish or "")
    # Gemini says STOP for a tool call too. OpenAI's clients look for "tool_calls".
    return "tool_calls" if reason == "stop" and called else reason


def usage_of(counts: Counts | None) -> dict | None:
    """None if a number is missing. Then the call is charged in full."""
    if not counts or counts.promptTokenCount is None or counts.totalTokenCount is None:
        return None
    prompt = counts.promptTokenCount + counts.toolUsePromptTokenCount
    # Thinking is billed as output, but counted apart. The total also shows a kind of token
    # that Google may add later.
    output = max(
        counts.candidatesTokenCount + counts.thoughtsTokenCount, counts.totalTokenCount - prompt
    )
    return {
        "prompt_tokens": prompt,
        "completion_tokens": output,
        "total_tokens": prompt + output,
        "prompt_tokens_details": {"cached_tokens": counts.cachedContentTokenCount},
        "completion_tokens_details": {"reasoning_tokens": counts.thoughtsTokenCount},
    }


def new_answer(kind: str, model: str) -> dict:
    name = f"chatcmpl-{uuid4().hex}"
    return {"id": name, "object": kind, "created": int(time.time()), "model": model}


def from_gemini(content: bytes, model: str) -> bytes:
    try:
        found = GeminiAnswer.model_validate_json(content)
    except ValidationError:
        return b'{"error": "not an answer from Gemini"}'
    usage = usage_of(found.usageMetadata)
    calls = found.tool_calls
    reason = finish_reason(found.finish, bool(calls))
    if found.error or not reason:
        return as_json({"error": "Gemini did not finish the answer", "usage": usage})
    # Thinking can use up the whole limit, so there may be no text at all. OpenAI has null only
    # next to tool calls.
    text = found.text or (None if calls else "")
    message: dict = {"role": "assistant", "content": text, "refusal": None}
    if calls:
        message["tool_calls"] = calls
    choice = {"index": 0, "message": message, "logprobs": None, "finish_reason": reason}
    whole = new_answer("chat.completion", model) | {"choices": [choice], "usage": usage}
    return json.dumps(whole, ensure_ascii=False).encode()


async def from_gemini_stream(data: AsyncIterator[bytes], model: str) -> AsyncIterator[bytes]:
    base = new_answer("chat.completion.chunk", model)

    def chunk(delta: dict, reason: str | None = None) -> bytes:
        choice = {"index": 0, "delta": delta, "finish_reason": reason}
        return json.dumps(base | {"choices": [choice]}, ensure_ascii=False).encode()

    called = 0
    finish = counts = None
    started = False
    async for event in data:
        try:
            found = GeminiAnswer.model_validate_json(event)
        except ValidationError:
            return  # without [DONE], so the app gets an error
        if found.error:
            return
        if not started:  # not earlier: the first piece ends the measured delay
            started = True
            yield chunk({"role": "assistant", "content": ""})
        if text := found.text:
            yield chunk({"content": text})
        for call in found.tool_calls:
            yield chunk({"tool_calls": [{"index": called} | call]})
            called += 1
        finish = found.finish or finish
        counts = found.usageMetadata or counts  # running totals, so the last one counts
    if not (reason := finish_reason(finish, bool(called))):
        return
    yield chunk({}, reason)
    if usage := usage_of(counts):
        yield json.dumps(base | {"choices": [], "usage": usage}).encode()
    yield b"[DONE]"
