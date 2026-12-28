"""Turn Anthropic and Gemini streams into OpenAI chat-completion chunks.

Both functions take the provider's events, already decoded from JSON, and yield
OpenAI chunks as they arrive. Nothing is held back until the end.

A provider error in the middle of a stream raises ProviderStreamError. An answer
that was cut off must never look like one that finished.
"""

import json
import time
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field


class ProviderStreamError(Exception):
    pass


@dataclass
class Chunks:
    """Builds chunks that share one id, as OpenAI's do."""

    model: str
    id: str = field(default_factory=lambda: f"chatcmpl-{uuid.uuid4().hex}")
    created: int = field(default_factory=lambda: int(time.time()))

    def make(self, delta: dict | None = None, finish: str | None = None, usage=None) -> dict:
        choices = []
        if usage is None:
            choices = [{"index": 0, "delta": delta or {}, "finish_reason": finish}]
        base = {
            "id": self.id,
            "object": "chat.completion.chunk",
            "created": self.created,
            "model": self.model,
            "choices": choices,
        }
        return base if usage is None else base | {"usage": usage}


def usage_of(prompt: int, completion: int, cached: int = 0) -> dict:
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
        "prompt_tokens_details": {"cached_tokens": cached},
    }


def tool_delta(index: int, arguments: str, call_id: str = "", name: str = "") -> dict:
    call: dict = {"index": index, "function": {"arguments": arguments}}
    if call_id:
        call |= {"id": call_id, "type": "function"}
        call["function"]["name"] = name
    return {"tool_calls": [call]}


ANTHROPIC_FINISH = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "model_context_window_exceeded": "length",
    "tool_use": "tool_calls",
    "refusal": "content_filter",
}


def from_anthropic(events: Iterable[dict], model: str) -> Iterator[dict]:
    chunks = Chunks(model)
    tool_index: dict[int, int] = {}  # Anthropic counts all blocks, OpenAI only tool calls
    usage: dict = {}
    finish = None
    ended = False

    for event in events:
        kind = event["type"]
        if kind == "message_start":
            usage |= event["message"].get("usage") or {}
            yield chunks.make({"role": "assistant", "content": ""})
        elif kind == "content_block_start" and event["content_block"]["type"] == "tool_use":
            block = event["content_block"]
            tool_index[event["index"]] = len(tool_index)
            yield chunks.make(tool_delta(len(tool_index) - 1, "", block["id"], block["name"]))
        elif kind == "content_block_delta":
            delta = event["delta"]
            if delta["type"] == "text_delta":
                yield chunks.make({"content": delta["text"]})
            elif delta["type"] == "input_json_delta" and event["index"] in tool_index:
                yield chunks.make(tool_delta(tool_index[event["index"]], delta["partial_json"]))
        elif kind == "message_delta":
            # These counts are running totals, so replace the old ones.
            usage |= {k: v for k, v in (event.get("usage") or {}).items() if v is not None}
            finish = event["delta"].get("stop_reason") or finish
        elif kind == "message_stop":
            ended = True
        elif kind == "error":
            raise ProviderStreamError(event["error"]["message"])
        # Pings, thinking and event types added later are skipped on purpose.

    if not ended:
        raise ProviderStreamError("the stream stopped before the answer was complete")
    yield chunks.make(finish=ANTHROPIC_FINISH.get(finish or "", "stop"))
    # Anthropic reports cached input separately; OpenAI includes it in the total.
    cached = usage.get("cache_read_input_tokens") or 0
    written = usage.get("cache_creation_input_tokens") or 0
    prompt = usage.get("input_tokens", 0) + cached + written
    yield chunks.make(usage=usage_of(prompt, usage.get("output_tokens", 0), cached))


GEMINI_FINISH = {"STOP": "stop", "MAX_TOKENS": "length"}


def from_gemini(events: Iterable[dict], model: str) -> Iterator[dict]:
    chunks = Chunks(model)
    usage: dict = {}
    finish = None
    tools = 0
    yield chunks.make({"role": "assistant", "content": ""})

    for event in events:
        if "error" in event:
            raise ProviderStreamError(event["error"]["message"])
        usage = event.get("usageMetadata") or usage
        if (event.get("promptFeedback") or {}).get("blockReason"):
            finish = "PROMPT_BLOCKED"
        for candidate in event.get("candidates") or []:
            for part in (candidate.get("content") or {}).get("parts") or []:
                if call := part.get("functionCall"):
                    # Gemini sends the arguments whole and may leave out the id.
                    call_id = call.get("id") or f"call_{uuid.uuid4().hex}"
                    arguments = json.dumps(call.get("args") or {}, ensure_ascii=False)
                    yield chunks.make(tool_delta(tools, arguments, call_id, call["name"]))
                    tools += 1
                elif part.get("text") and not part.get("thought"):
                    yield chunks.make({"content": part["text"]})
            finish = candidate.get("finishReason") or finish

    if finish is None:
        raise ProviderStreamError("the stream stopped before the answer was complete")
    reason = GEMINI_FINISH.get(finish, "content_filter")
    # Gemini says STOP for a tool call too. OpenAI clients look for "tool_calls".
    yield chunks.make(finish="tool_calls" if tools and reason == "stop" else reason)
    # Thinking tokens are billed as output but counted separately.
    completion = usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0)
    cached = usage.get("cachedContentTokenCount", 0)
    yield chunks.make(usage=usage_of(usage.get("promptTokenCount", 0), completion, cached))
