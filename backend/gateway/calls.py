"""One call and its record: which app, provider, model, status, delay, tokens and cost.

Never the text of a question or an answer. A model's name comes from the caller, so it is kept only
when we have a price for it or when the provider answered it. Anything else could be such a text.
"""

import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_UP, Decimal
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError, WrapValidator

from backend.gateway.ledger import NOT_SAID, App, Ledger, Limits, Price, Result
from backend.gateway.watch import Watch

NANOS = 10**9  # in one dollar
CALLER_LEFT = 499  # not an official status, but nginx also uses it for this

# A larger number is a mistake, and the database could not store it.
WHOLE_NUMBER = re.compile(r"[0-9]{1,15}")
Count = Annotated[int, Field(ge=0, le=10**9)]


def or_nothing(value: Any, check: Any) -> Any:
    """A strange value must not hide the numbers that we charge for. Without it, the call costs at
    least as much."""
    try:
        return check(value)
    except ValidationError:
        return None


class InputDetails(BaseModel):
    cached_tokens: Annotated[Count | None, WrapValidator(or_nothing)] = None
    # OpenAI and OpenRouter: https://developers.openai.com/api/docs/guides/prompt-caching
    # (checked 2026-12-29)
    cache_write_tokens: Annotated[Count | None, WrapValidator(or_nothing)] = None


class OutputDetails(BaseModel):
    reasoning_tokens: Count | None = None


class Usage(BaseModel):
    prompt_tokens: Count
    completion_tokens: Count
    # Only OpenRouter: what it charged, in dollars.
    cost: Annotated[
        Annotated[Decimal, Field(ge=0, le=1_000_000)] | None, WrapValidator(or_nothing)
    ] = None
    prompt_tokens_details: Annotated[InputDetails | None, WrapValidator(or_nothing)] = None
    completion_tokens_details: Annotated[OutputDetails | None, WrapValidator(or_nothing)] = None


def read_limits(headers: Mapping[str, str]) -> Limits:
    """OpenAI, Groq and sometimes OpenRouter send these names. What a number counts for differs:
    see docs/guides/providers.md."""
    found = []
    for name in ("remaining-requests", "limit-requests", "remaining-tokens", "limit-tokens"):
        value = headers.get(f"x-ratelimit-{name}", "")
        found.append(int(value) if WHOLE_NUMBER.fullmatch(value) else None)
    return Limits(*found)


@dataclass
class Call:
    ledger: Ledger
    app: App
    began: float
    watch: Watch
    backup_of: UUID | None = None  # the first try, if this is the second one
    provider: str | None = None
    model: str | None = None
    price: Price | None = None
    id: UUID | None = None
    limits: Limits = NOT_SAID
    answered: float | None = None  # when the first piece of a stream was ready

    def ms(self, until: float) -> int:
        return round((until - self.began) * 1000)

    async def reserve(self, provider_key: UUID, price: Price, most: int) -> bool:
        """False if it does not fit under the cap. Without this, nothing may be sent."""
        assert self.provider and self.model  # noqa: S101  for the type checker
        self.price = price
        self.id = await self.ledger.reserve(
            self.app, provider_key, self.provider, self.model, most, self.backup_of
        )
        return self.id is not None

    async def start_free(self, provider_key: UUID) -> bool:
        """False if the key is no longer marked free. Without this, nothing may be sent."""
        assert self.model  # noqa: S101  for the type checker
        self.id = await self.ledger.start_free(self.app, provider_key, self.model, self.backup_of)
        return self.id is not None

    async def settle(self, status: int, usage: Usage | None, not_billed: bool = False) -> None:
        """Without a count of tokens, the whole reservation is charged. A free call reserved 0."""
        assert self.id  # noqa: S101  for the type checker
        self.watch.step("settle")
        cost = 0 if not_billed else None
        if usage and self.price:
            input = usage.prompt_tokens_details or InputDetails()
            cost = self.price.cost(
                usage.prompt_tokens,
                usage.completion_tokens,
                input.cached_tokens or 0,
                input.cache_write_tokens,
            )
            if usage.cost:  # the bill can hold something that is not a token
                billed = (usage.cost * NANOS).to_integral_value(ROUND_UP)
                cost = max(cost, int(billed))
        now = time.monotonic()
        # Until the app could get the answer, or the first piece of a stream; and until the end.
        delay, total = self.ms(self.answered or now), self.ms(now)
        result = Result(status, delay, cost, limits=self.limits, total_ms=total)
        if status == 200 or self.answered:  # so the provider knows this model
            result.model = self.model
        if usage:
            result.input_tokens = usage.prompt_tokens
            result.output_tokens = usage.completion_tokens
            if usage.prompt_tokens_details:
                result.cached_tokens = usage.prompt_tokens_details.cached_tokens
            if usage.completion_tokens_details:
                result.thinking_tokens = usage.completion_tokens_details.reasoning_tokens
        await self.ledger.settle(self.id, result)

    async def refused(self, status: int) -> None:
        """Nothing was sent, so there is no cost. A call that was sent has its record already."""
        if not self.id:
            self.watch.step("record")
            delay = self.ms(time.monotonic())
            model = self.model if self.price else None  # at the cap, so we have a price for it
            await self.ledger.refused(self.app, self.provider, model, status, delay)
