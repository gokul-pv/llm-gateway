"""What an app may ask for, read once into one strict object.

The fields are those of OpenAI's chat completions, taken from the types in its Python
library. A field we do not know could change the cost (five answers cost five times as
much), so it is refused and not passed on. Refused for that reason: images, audio and files,
which cost more than their bytes suggest; web search, moderation, predicted output and
settings of the prompt cache, which are billed on top.

Wrong values are refused here as well, because a call that the provider refuses is still
charged.
"""

import asyncio
import json
import re
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    FailFast,
    Field,
    JsonValue,
    Tag,
    ValidationError,
    model_validator,
)
from starlette.requests import ClientDisconnect, Request

from backend.gateway import limits
from backend.gateway.errors import Refusal

DEFAULT_MAX_OUTPUT = 4096
# Far above what models can write today. It keeps every cost inside the database's numbers.
OutputLimit = Annotated[int, Field(ge=1, le=1_000_000)]
Penalty = Annotated[float, Field(ge=-2, le=2)]
Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
# A list with at least one entry. It stops at the first mistake: collecting a million of them
# would keep the gateway busy.
type Many[T] = Annotated[list[T], Field(min_length=1), FailFast()]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class TextPart(Strict):
    type: Literal["text"]
    text: str


class RefusalPart(Strict):
    type: Literal["refusal"]
    refusal: str


# Naming the two choices keeps an error to one line, about the choice that was meant.
def text_or_parts(value: object) -> str:
    return "parts" if isinstance(value, list) else "text"


def text_or_list(value: object) -> str:
    return "list" if isinstance(value, list) else "text"


def word_or_named(value: object) -> str:
    return "named" if isinstance(value, dict) else "word"


Text = Annotated[
    Annotated[str, Tag("text")] | Annotated[Many[TextPart], Tag("parts")],
    Discriminator(text_or_parts),
]
AnswerPart = Annotated[TextPart | RefusalPart, Discriminator("type")]
AnswerText = Annotated[
    Annotated[str, Tag("text")] | Annotated[Many[AnswerPart], Tag("parts")],
    Discriminator(text_or_parts),
]
Stop = Annotated[
    Annotated[str, Tag("text")]
    | Annotated[list[str], Field(min_length=1, max_length=4), Tag("list")],
    Discriminator(text_or_list),
]


class Instruction(Strict):
    role: Literal["system", "developer"]
    content: Text
    name: str | None = None


class UserMessage(Strict):
    role: Literal["user"]
    content: Text
    name: str | None = None


class CalledFunction(Strict):
    name: Name
    arguments: str  # written by the model, so it may not even be JSON
    # OpenAI's library adds "parsed" fields and "index" when it puts a stream together.
    parsed_arguments: Annotated[JsonValue, Field(exclude=True)] = None


class GoogleExtra(Strict):
    thought_signature: str


class ExtraContent(Strict):
    google: GoogleExtra


class ToolCall(Strict):
    id: str
    type: Literal["function"]
    function: CalledFunction
    # Gemini needs this back. It has no place in OpenAI's format, so OpenAI does not get it.
    extra_content: Annotated[ExtraContent | None, Field(exclude=True)] = None
    index: Annotated[int | None, Field(exclude=True)] = None  # added by the library, as above


def none_if_empty(value: object) -> object:
    """Some providers write an empty list into an answer without tool calls."""
    return None if value == [] else value


class AssistantMessage(Strict):
    role: Literal["assistant"]
    content: AnswerText | None = None
    name: str | None = None
    refusal: str | None = None
    tool_calls: Annotated[Many[ToolCall] | None, BeforeValidator(none_if_empty)] = None
    # Apps send an earlier answer back as it was, including these empty fields.
    annotations: Annotated[list | None, Field(max_length=0, exclude=True)] = None
    audio: Annotated[None, Field(exclude=True)] = None
    function_call: Annotated[None, Field(exclude=True)] = None
    parsed: Annotated[JsonValue, Field(exclude=True)] = None
    # What other providers than OpenAI add for the thoughts of a model.
    reasoning: Annotated[JsonValue, Field(exclude=True)] = None
    reasoning_content: Annotated[JsonValue, Field(exclude=True)] = None
    reasoning_details: Annotated[list[JsonValue] | None, Field(exclude=True)] = None

    @model_validator(mode="after")
    def says_something(self) -> "AssistantMessage":
        if self.content is None and self.refusal is None and self.tool_calls is None:
            raise ValueError("content or tool_calls is needed")
        return self


class ToolMessage(Strict):
    role: Literal["tool"]
    content: Text
    tool_call_id: str


Message = Annotated[
    Instruction | UserMessage | AssistantMessage | ToolMessage, Discriminator("role")
]


class Function(Strict):
    name: Name
    description: str | None = None
    parameters: dict[str, JsonValue] | None = None
    strict: bool | None = None


class Tool(Strict):
    type: Literal["function"]  # other tools run at the provider, which bills them separately
    function: Function


class FunctionName(Strict):
    name: Name


class NamedTool(Strict):
    type: Literal["function"]
    function: FunctionName


ToolChoice = Annotated[
    Annotated[Literal["none", "auto", "required"], Tag("word")]
    | Annotated[NamedTool, Tag("named")],
    Discriminator(word_or_named),
]


class JsonSchema(Strict):
    name: Name
    description: str | None = None
    schema_: Annotated[dict[str, JsonValue] | None, Field(alias="schema")] = None
    strict: bool | None = None


class PlainFormat(Strict):
    type: Literal["text", "json_object"]


class SchemaFormat(Strict):
    type: Literal["json_schema"]
    json_schema: JsonSchema


class StreamOptions(Strict):
    include_usage: bool = False


class ChatRequest(Strict):
    # The provider's name, a slash and its own name for the model: openai/gpt-...
    model: Annotated[str, Field(max_length=200, pattern=r"^[\x21-\x7e]+$")]
    messages: Many[Message]

    # Read by the gateway, which decides what it sends instead.
    max_completion_tokens: OutputLimit | None = None
    max_tokens: OutputLimit | None = None  # the older name for the same limit
    n: Literal[1] | None = None  # more answers cost more
    service_tier: Literal["default"] | None = None  # the others have other prices
    stream: bool | None = None
    stream_options: StreamOptions | None = None

    # Passed on as they are.
    frequency_penalty: Penalty | None = None
    logit_bias: dict[str, Annotated[int, Field(ge=-100, le=100)]] | None = None
    logprobs: bool | None = None
    metadata: (
        Annotated[
            dict[Annotated[str, Field(max_length=64)], Annotated[str, Field(max_length=512)]],
            Field(max_length=16),
        ]
        | None
    ) = None
    parallel_tool_calls: bool | None = None
    presence_penalty: Penalty | None = None
    prompt_cache_key: str | None = None
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"] | None = (
        None  # reasoning counts as output, so the output limit covers it
    )
    response_format: Annotated[PlainFormat | SchemaFormat, Discriminator("type")] | None = None
    safety_identifier: Annotated[str, Field(max_length=128)] | None = None
    seed: Annotated[int, Field(ge=-(2**63), lt=2**63)] | None = None
    stop: Stop | None = None
    store: bool | None = None
    temperature: Annotated[float, Field(ge=0, le=2)] | None = None
    tool_choice: ToolChoice | None = None
    tools: Many[Tool] | None = None
    top_logprobs: Annotated[int, Field(ge=0, le=20)] | None = None
    top_p: Annotated[float, Field(ge=0, le=1)] | None = None
    user: str | None = None
    verbosity: Literal["low", "medium", "high"] | None = None

    @property
    def max_output(self) -> int:
        """A call without a limit has no highest cost, so there is always one."""
        return self.max_completion_tokens or self.max_tokens or DEFAULT_MAX_OUTPUT

    @property
    def show_usage(self) -> bool:
        return self.stream_options is not None and self.stream_options.include_usage


def as_json(body: dict) -> bytes:
    try:
        return json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
    except ValueError:  # Python reads 1e999 and NaN, but JSON has no such numbers
        message = "A number in the request is not a proper JSON number."
        raise Refusal(400, "invalid_request", message) from None


# Longer than each field we know, and shorter than a key of any provider.
FIELD = re.compile(r"\w{1,30}", re.ASCII)


async def read_body(request: Request) -> bytes:
    """Counts while reading, because a caller can leave the size out or lie about it."""
    body = bytearray()
    try:
        async with asyncio.timeout(limits.BODY_SECONDS):
            async for part in request.stream():
                body += part
                if len(body) > limits.MAX_BODY_BYTES:
                    message = f"The request is larger than {limits.MAX_BODY_BYTES} bytes."
                    raise Refusal(413, "request_too_large", message)
    except TimeoutError:
        message = f"The request did not arrive within {limits.BODY_SECONDS:g} seconds."
        # Without "close", the slow caller would keep the connection.
        close = {"Connection": "close"}
        raise Refusal(408, "request_too_slow", message, headers=close) from None
    except ClientDisconnect:
        raise Refusal(400, "request_incomplete", "The request ended too early.") from None
    return bytes(body)


def read_request(body: bytes) -> ChatRequest:
    try:
        return ChatRequest.model_validate_json(body)
    except ValidationError as problem:
        first = problem.errors(include_url=False, include_input=False)[0]
    # A field that we do not know has the caller's own name, and that could be a key.
    names = [str(part) if FIELD.fullmatch(str(part)) else "?" for part in first["loc"]]
    where = ".".join(names)
    what = first["msg"]
    if first["type"] == "extra_forbidden":
        what = "The gateway does not know or does not support this field."
    if first["type"] == "union_tag_invalid":  # Pydantic's own text repeats what was sent
        what = f"Input should be one of {first['ctx']['expected_tags']}"
    field = names[0] if names else None
    raise Refusal(400, "invalid_request", f"{where}: {what}" if where else what, param=field)
