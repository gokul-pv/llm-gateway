"""What differs between providers. The rest of a call is the same for all of them."""

from collections.abc import AsyncIterator
from typing import Protocol

from backend.gateway.request import ChatRequest

# The only addresses a key is ever sent to. They never come from a caller or a setting.
ADDRESSES = {"openai": "https://api.openai.com/v1"}


class Provider(Protocol):
    def path(self, model: str, stream: bool) -> str: ...

    def login(self, key: str) -> dict[str, str]:
        """The header with the key."""

    def request(self, asked: ChatRequest, model: str) -> bytes: ...

    def answer(self, content: bytes, model: str) -> bytes:
        """A whole answer with status 200, in OpenAI's format."""

    def events(self, data: AsyncIterator[bytes], model: str) -> AsyncIterator[bytes]:
        """The same for a stream. It ends with [DONE] only if the answer is complete."""


class OpenAICompatible:
    def path(self, model: str, stream: bool) -> str:
        return "/chat/completions"

    def login(self, key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}"}

    def request(self, asked: ChatRequest, model: str) -> bytes:
        return asked.for_provider(model)

    def answer(self, content: bytes, model: str) -> bytes:
        return content

    def events(self, data: AsyncIterator[bytes], model: str) -> AsyncIterator[bytes]:
        return data


PROVIDERS: dict[str, Provider] = {"openai": OpenAICompatible()}
