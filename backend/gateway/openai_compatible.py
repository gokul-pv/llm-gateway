"""Providers that take OpenAI's format, or say so. Each one's differences are settings.

What a provider cannot do is refused before it costs anything, if leaving it out would change
the answer. Labels, which change nothing, are left out. The guide docs/guides/providers.md
has the whole list, and a test compares it with these settings.
"""

import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field

from pydantic import BaseModel

from backend.gateway.errors import Refusal
from backend.gateway.ledger import Price
from backend.gateway.request import (
    AssistantMessage,
    ChatRequest,
    Message,
    RefusalPart,
    SchemaFormat,
    ToolMessage,
    as_json,
)
from backend.gateway.schema_size import added_by_references

# The gateway reads these itself and decides what it sends instead.
OURS = {"model", "messages", "max_completion_tokens", "max_tokens", "n", "service_tier"} | {
    "stream",
    "stream_options",
}
# Apps often send these although they change nothing, so they are no reason to refuse a call.
WITHOUT_EFFECT: dict = {
    "frequency_penalty": 0,
    "logit_bias": {},
    "logprobs": False,
    "parallel_tool_calls": True,
    "presence_penalty": 0,
    "response_format": {"type": "text"},
    "top_logprobs": 0,
}
WITHOUT_COUNTERPART = "This provider does not support it."


def refuse(name: str, why: str) -> Refusal:
    return Refusal(400, "invalid_request", f"{name}: {why}", param=name)


def dump(value: BaseModel, exclude: set[str] | None = None) -> dict:
    """Without Pydantic's warnings: they would write a part of the request into the log."""
    return value.model_dump(exclude=exclude, exclude_unset=True, by_alias=True, warnings=False)


def one_text(message: Message) -> str | None:
    content = message.content
    if isinstance(content, list):
        return "".join(p.refusal if isinstance(p, RefusalPart) else p.text for p in content)
    if content is None and isinstance(message, AssistantMessage):
        return message.refusal
    return content


def plain(message: Message) -> dict:
    """Only what every provider's own description has: four roles, and one text."""
    if not isinstance(message, ToolMessage) and message.name:
        raise refuse("messages", "This provider has no place for the name of a speaker.")
    role = "system" if message.role == "developer" else message.role
    found: dict = {"role": role, "content": one_text(message)}
    if isinstance(message, ToolMessage):
        found["tool_call_id"] = message.tool_call_id
    if isinstance(message, AssistantMessage) and message.tool_calls:
        found["tool_calls"] = [dump(call) for call in message.tool_calls]
    return found


def in_dollars(nanos: int) -> str:
    return f"{nanos // 10**9}.{nanos % 10**9:09d}"


@dataclass(frozen=True)
class OpenAICompatible:
    address: str
    name: str
    company: str  # who gets the text of a call
    limit: str = "max_completion_tokens"  # the name of the field for the most output
    always: Mapping = field(default_factory=dict)  # sent with every call
    refused: frozenset[str] = frozenset()
    dropped: frozenset[str] = frozenset()
    plain_messages: bool = False
    strict_tools: bool = True  # takes the field "strict" of a tool
    many_sellers: bool = False  # OpenRouter: each has its own price and its own abilities
    refusals_are_free: bool = False
    # Names of models that also cost something for each search, or run other models. A price for
    # tokens cannot limit that.
    billed_extra: re.Pattern | None = None
    # Its models for chat, if it publishes no prices. The other providers' are in prices.csv.
    without_price: tuple[str, ...] = ()

    def only_tokens(self, model: str) -> bool:
        return not (self.billed_extra and self.billed_extra.search(model))

    def path(self, model: str, stream: bool) -> str:
        return "/chat/completions"

    def login(self, key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}"}

    def request(self, asked: ChatRequest, model: str, price: Price | None) -> bytes:
        if price and not self.only_tokens(model):
            message = f"{model} costs more than its tokens, so its cost cannot be limited."
            raise Refusal(400, "model_without_price", message, param="model")
        # Unset and not None: a null inside a schema or a message has a meaning.
        given = dump(asked, exclude=OURS)
        body: dict = {"model": model, "messages": self.messages(asked)}
        for name, value in given.items():
            if value is None or name in self.dropped:
                continue
            if name in self.refused:
                if name in WITHOUT_EFFECT and value == WITHOUT_EFFECT[name]:
                    continue
                raise refuse(name, WITHOUT_COUNTERPART)
            body[name] = value
        if not self.strict_tools:
            for tool in body.get("tools", []):
                tool["function"].pop("strict", None)
        body |= {self.limit: asked.max_output, **self.always}
        if self.many_sellers:
            # Without this, a seller that does not know a field ignores it, even the output limit.
            body["provider"] = {"require_parameters": True}
            if price:
                rates = price.steps[0]
                most = {"prompt": in_dollars(rates.input), "completion": in_dollars(rates.output)}
                body["provider"]["max_price"] = most | {"request": "0"}
        if asked.stream:
            # Always ask for the token count. Without it we do not know the cost.
            body |= {"stream": True, "stream_options": {"include_usage": True}}
        return as_json(body)

    def messages(self, asked: ChatRequest) -> list[dict]:
        if self.plain_messages:
            return [plain(message) for message in asked.messages]
        found = [dump(message) for message in asked.messages]
        for sent in found:
            if sent.get("tool_calls", ()) is None:  # OpenAI's library writes it, no provider asks
                del sent["tool_calls"]
        if self.many_sellers:  # some models need their own reasoning back to go on after a tool
            for message, sent in zip(asked.messages, found, strict=True):
                if isinstance(message, AssistantMessage) and message.reasoning_details:
                    sent["reasoning_details"] = message.reasoning_details
        return found

    def most_input(self, asked: ChatRequest, body: bytes) -> int:
        # We assume that a token covers at least one byte. This holds for text only; request.py
        # allows nothing else. What a model reads besides our text is shorter than the JSON around
        # it: measured in experiments/tokens.
        schemas = [(tool.function.parameters, "tools") for tool in asked.tools or []]
        if isinstance(asked.response_format, SchemaFormat):
            schemas.append((asked.response_format.json_schema.schema_, "response_format"))
        return len(body) + sum(
            added_by_references(schema or {}, field, strict=False) for schema, field in schemas
        )

    def answer(self, content: bytes, model: str) -> bytes:
        return content

    def events(self, data: AsyncIterator[bytes], model: str) -> AsyncIterator[bytes]:
        return data
