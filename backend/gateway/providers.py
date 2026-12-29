"""What differs between providers. The rest of a call is the same for all of them."""

from collections.abc import AsyncIterator
from typing import Protocol
from urllib.parse import quote

from backend.gateway.gemini import from_gemini, from_gemini_stream, most_input, to_gemini
from backend.gateway.request import ChatRequest

# The only addresses a key is ever sent to. They never come from a caller or a setting.
ADDRESSES = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1",
}


class Provider(Protocol):
    def path(self, model: str, stream: bool) -> str: ...

    def login(self, key: str) -> dict[str, str]:
        """The header with the key."""

    def request(self, asked: ChatRequest, model: str) -> bytes: ...

    def most_input(self, asked: ChatRequest, body: bytes) -> int:
        """The most input tokens that we expect the provider to bill, for the reservation."""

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

    def most_input(self, asked: ChatRequest, body: bytes) -> int:
        # We assume that a token covers at least one byte. This holds for text only; request.py
        # allows nothing else.
        return len(body)

    def answer(self, content: bytes, model: str) -> bytes:
        return content

    def events(self, data: AsyncIterator[bytes], model: str) -> AsyncIterator[bytes]:
        return data


class Gemini:
    def path(self, model: str, stream: bool) -> str:
        way = "streamGenerateContent?alt=sse" if stream else "generateContent"
        # The name comes from the caller, so it must not change the rest of the address.
        return f"/models/{quote(model, safe='')}:{way}"

    def login(self, key: str) -> dict[str, str]:
        return {"x-goog-api-key": key}

    def request(self, asked: ChatRequest, model: str) -> bytes:
        return to_gemini(asked, model)

    def most_input(self, asked: ChatRequest, body: bytes) -> int:
        return most_input(asked, body)

    def answer(self, content: bytes, model: str) -> bytes:
        return from_gemini(content, model)

    def events(self, data: AsyncIterator[bytes], model: str) -> AsyncIterator[bytes]:
        return from_gemini_stream(data, model)


PROVIDERS: dict[str, Provider] = {"openai": OpenAICompatible(), "gemini": Gemini()}
