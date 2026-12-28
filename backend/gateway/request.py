"""What an app may ask for, read once into one strict object.

A field we do not know could change the cost (five answers cost five times as much), so it
is refused and not passed on. For the same reason only text is allowed so far.
"""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.gateway.errors import Refusal

DEFAULT_MAX_OUTPUT = 4096
# Far above what models can write today. It keeps every cost inside the database's numbers.
OutputLimit = Annotated[int, Field(ge=1, le=1_000_000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Message(Strict):
    role: Literal["system", "developer", "user", "assistant"]
    content: str


class StreamOptions(Strict):
    include_usage: bool = False


class ChatRequest(Strict):
    # The provider's name, a slash and its own name for the model: openai/gpt-...
    model: Annotated[str, Field(max_length=200, pattern=r"^[\x21-\x7e]+$")]
    messages: Annotated[list[Message], Field(min_length=1)]
    max_completion_tokens: OutputLimit | None = None
    max_tokens: OutputLimit | None = None  # the older name for the same limit
    stream: bool = False
    stream_options: StreamOptions = StreamOptions()

    @property
    def max_output(self) -> int:
        """A call without a limit has no highest cost, so there is always one."""
        return self.max_completion_tokens or self.max_tokens or DEFAULT_MAX_OUTPUT

    def for_provider(self, model: str) -> bytes:
        body: dict = {
            "model": model,
            "messages": [message.model_dump() for message in self.messages],
            "max_completion_tokens": self.max_output,
        }
        if self.stream:
            # Always ask for the token count. Without it we do not know the cost.
            body |= {"stream": True, "stream_options": {"include_usage": True}}
        return json.dumps(body, ensure_ascii=False).encode()


def read_request(body: bytes) -> ChatRequest:
    try:
        return ChatRequest.model_validate_json(body)
    except ValidationError as problem:
        first = problem.errors(include_url=False, include_context=False, include_input=False)[0]
        where = ".".join(str(part) for part in first["loc"])
        message = f"{where}: {first['msg']}" if where else first["msg"]
        raise Refusal(400, "invalid_request", message) from None
