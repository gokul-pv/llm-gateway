"""The registry of providers, and what differs between them. The rest of a call is the same.

Each provider is a strategy: forward.py calls the same methods for all of them and never asks
which one it is. Another OpenAI-compatible provider is one entry here and one part in the guide.
Another format is an adapter like gemini.py.
"""

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote

from backend.gateway.gemini import from_gemini, from_gemini_stream, most_input, to_gemini
from backend.gateway.ledger import Price
from backend.gateway.openai_compatible import OpenAICompatible
from backend.gateway.request import ChatRequest


class Provider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def company(self) -> str:
        """Who gets the text of a call. The page says it before somebody chooses a backup."""

    @property
    def address(self) -> str: ...

    @property
    def refusals_are_free(self) -> bool:
        """Only if the provider says that it bills nothing for an answer with status 4xx or 5xx."""

    @property
    def without_price(self) -> tuple[str, ...]:
        """Models to show although we know no price. Any other model works too."""

    def only_tokens(self, model: str) -> bool:
        """Do tokens alone decide what this model costs? If not, a cap cannot hold."""

    def path(self, model: str, stream: bool) -> str: ...

    def login(self, key: str) -> dict[str, str]:
        """The header with the key."""

    def request(self, asked: ChatRequest, model: str, price: Price | None) -> bytes:
        """Refuses what the provider cannot do. Without a price, the key is marked free."""

    def most_input(self, asked: ChatRequest, body: bytes) -> int:
        """The most input tokens that we expect the provider to bill, for the reservation."""

    def answer(self, content: bytes, model: str) -> bytes:
        """A whole answer with status 200, in OpenAI's format."""

    def events(self, data: AsyncIterator[bytes], model: str) -> AsyncIterator[bytes]:
        """The same for a stream. It ends with [DONE] only if the answer is complete."""


@dataclass(frozen=True)
class Gemini:
    address: str
    name: str = "Gemini"
    company: str = "Google"
    # https://aistudio.google.com/docs/billing#am-i-charged-for-failed-requests (checked 2026-12-29)
    refusals_are_free: bool = True
    without_price: tuple[str, ...] = ()

    def only_tokens(self, model: str) -> bool:
        return True  # searches and pictures cost more, but we never ask for them

    def path(self, model: str, stream: bool) -> str:
        way = "streamGenerateContent?alt=sse" if stream else "generateContent"
        # The name comes from the caller, so it must not change the rest of the address.
        return f"/models/{quote(model, safe='')}:{way}"

    def login(self, key: str) -> dict[str, str]:
        return {"x-goog-api-key": key}

    def request(self, asked: ChatRequest, model: str, price: Price | None) -> bytes:
        return to_gemini(asked, model)

    def most_input(self, asked: ChatRequest, body: bytes) -> int:
        return most_input(asked, body)

    def answer(self, content: bytes, model: str) -> bytes:
        return from_gemini(content, model)

    def events(self, data: AsyncIterator[bytes], model: str) -> AsyncIterator[bytes]:
        return from_gemini_stream(data, model)


LABELS = frozenset({"metadata", "safety_identifier", "store"})

# The only addresses a key is ever sent to. They never come from a caller or a setting.
# The differences come from the providers' own documents, linked in docs/guides/providers.md.
PROVIDERS: dict[str, Provider] = {
    "openai": OpenAICompatible(
        "https://api.openai.com/v1",
        "OpenAI",
        "OpenAI",
        # When it is missing, OpenAI uses the setting of the project, which can be a more
        # expensive one than we reserve for.
        always={"service_tier": "default"},
        billed_extra=re.compile("search|deep-research", re.IGNORECASE),
    ),
    "gemini": Gemini("https://generativelanguage.googleapis.com/v1"),
    "nvidia": OpenAICompatible(
        "https://integrate.api.nvidia.com/v1",
        "NVIDIA",
        "NVIDIA",
        limit="max_tokens",
        refused=frozenset(
            {"logit_bias", "logprobs", "parallel_tool_calls", "response_format"}
            | {"seed", "top_logprobs", "verbosity"}
        ),
        dropped=LABELS | {"prompt_cache_key", "user"},
        plain_messages=True,
        strict_tools=False,
        # NVIDIA bills nothing for tokens. In https://integrate.api.nvidia.com/v1/models, and with
        # /v1/chat/completions on the model's own page (checked 2026-12-30).
        without_price=(
            "minimaxai/minimax-m3.1-flash",
            "moonshotai/kimi-k3.1-pro",
            "nvidia/ising-calibration-1.5-31b",
            "nvidia/llama-3.1-nemoguard-8b-topic-control",
            "nvidia/llama-3.1-nemotron-safety-guard-8b-v3",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
            "nvidia/nemotron-3-ultra-550b-a55b",
            "nvidia/nemotron-3.5-bolt-e4b",
            "nvidia/nemotron-3.5-lightning-30b-a3b",
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "nvidia/riva-translate-4b-instruct-v2",
            "poolside/laguna-xs-2.1",
            "qwen/qwen4-35b-a3b",
            "stepfun-ai/step-5-preview",
            "thinkingmachines/inkling-2-mini",
            "thinkingmachines/inkling-2-small",
            "z-ai/glm-5.3-flash",
        ),
    ),
    "groq": OpenAICompatible(
        "https://api.groq.com/openai/v1",
        "Groq",
        "Groq",
        always={"service_tier": "on_demand"},
        refused=frozenset(
            {"frequency_penalty", "logit_bias", "logprobs", "presence_penalty"}
            | {"top_logprobs", "verbosity"}
        ),
        dropped=LABELS | {"prompt_cache_key"},
        plain_messages=True,
        billed_extra=re.compile("compound", re.IGNORECASE),  # searches the web by itself
    ),
    "openrouter": OpenAICompatible(
        "https://openrouter.ai/api/v1",
        "OpenRouter",
        "OpenRouter and a seller that it picks",
        # More sellers list this older name, and only those that list it are used.
        limit="max_tokens",
        # A user can switch web search on for the whole account. It is billed on top.
        always={"service_tier": "default", "plugins": [{"id": "web", "enabled": False}]},
        dropped=LABELS,
        many_sellers=True,
        # Under "Are failed or fallback attempts billed?" (checked 2026-12-29):
        # https://openrouter.ai/pricing
        refusals_are_free=True,
        # Presets, OpenRouter's own routers, each ending that we do not know, like ":online", and
        # models that search by themselves. The highest price we send does not limit searches.
        billed_extra=re.compile(
            r"@|^openrouter/|^perplexity/|search-preview|deep-research"
            r"|:(?!(free|nitro|floor|exacto|tee)(:|$))",
            re.IGNORECASE,
        ),
    ),
    "wandb": OpenAICompatible(
        "https://api.inference.wandb.ai/v1",
        "W&B Inference",
        "CoreWeave (Weights & Biases)",
        # It ignores what it does not know, without an error.
        refused=frozenset({"verbosity"}),
        dropped=LABELS | {"prompt_cache_key", "user"},
        plain_messages=True,
        strict_tools=False,
    ),
}
