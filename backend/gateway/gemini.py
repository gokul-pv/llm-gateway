"""Gemini's own format, in both directions.

What has no place in it is refused, if leaving it out would change the answer. The list, and
why the thought signature travels with the tool call, are in
docs/decisions/0015-gemini-translation.md.
"""

from pydantic import JsonValue, TypeAdapter, ValidationError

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

# Google's own word for "this tool call has no signature":
# https://aistudio.google.com/docs/thought-signatures?generate-content=true#faqs
# (checked 2026-12-29)
NO_SIGNATURE = "skip_thought_signature_validator"
MODES = {"none": "NONE", "auto": "AUTO", "required": "ANY"}
JSON_OBJECT = TypeAdapter(dict[str, JsonValue])


def refuse(field: str, why: str) -> Refusal:
    return Refusal(400, "invalid_request", f"{field}: {why}", param=field)


def check_supported(asked: ChatRequest) -> None:
    for field in ("logit_bias", "logprobs", "top_logprobs", "verbosity"):
        if getattr(asked, field):
            raise refuse(field, "Gemini has no such setting.")
    if asked.parallel_tool_calls is False:
        raise refuse("parallel_tool_calls", "Gemini cannot be limited to one tool call.")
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
