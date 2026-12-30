"""How close each model came to the limits of its provider in the last day.

What is used and left are the provider's own numbers, because calls outside the gateway count too.
Our own count is only the highest minute: for Gemini, which sends no limits, it is all we know.
"""

from datetime import datetime
from typing import Literal, NamedTuple

from fastapi import APIRouter, Request
from pydantic import BaseModel, computed_field

from backend.control.sessions import database

router = APIRouter()
Window = Literal["minute", "day"]


class Windows(NamedTuple):
    requests: Window
    tokens: Window


# Only what a provider's documents say. Anything else would be a guess that looks like a fact.
# Groq: https://console.groq.com/docs/rate-limits (checked 2026-12-29)
WINDOWS = {"groq": Windows(requests="day", tokens="minute")}

# A call that was never sent has no provider key, so it does not count here.
LIMITS = """
WITH recent AS (
    SELECT provider_key_id, provider, model, created_at, input_tokens, output_tokens,
        requests_left, requests_limit, tokens_left, tokens_limit
    FROM calls
    WHERE workspace_id = $1 AND created_at > now() - interval '1 day'
        AND provider_key_id IS NOT NULL AND model IS NOT NULL
), minutes AS (
    SELECT provider_key_id, provider, model, count(*) AS calls,
        coalesce(sum(input_tokens), 0) + coalesce(sum(output_tokens), 0) AS tokens
    FROM recent GROUP BY provider_key_id, provider, model, date_trunc('minute', created_at)
), highest AS (
    SELECT provider_key_id, provider, model, max(calls) AS most_calls, max(tokens) AS most_tokens
    FROM minutes GROUP BY provider_key_id, provider, model
), said AS (
    SELECT DISTINCT ON (provider_key_id, model) provider_key_id, model, created_at AS at,
        requests_left, requests_limit, tokens_left, tokens_limit
    FROM recent WHERE requests_limit IS NOT NULL OR tokens_limit IS NOT NULL
    ORDER BY provider_key_id, model, created_at DESC
)
SELECT h.provider, h.model, h.most_calls, h.most_tokens, s.at,
    s.requests_left, s.requests_limit, s.tokens_left, s.tokens_limit
FROM highest h
    JOIN provider_keys k ON k.id = h.provider_key_id AND k.workspace_id = $1
        AND k.encrypted_key IS NOT NULL
    LEFT JOIN said s ON s.provider_key_id = h.provider_key_id AND s.model = h.model
ORDER BY h.provider, h.model
"""


class ModelLimits(BaseModel):
    provider: str
    model: str
    most_calls: int  # in one minute of the last day, through the gateway
    most_tokens: int
    at: datetime | None  # when the provider said the numbers below. None: it said nothing
    requests_left: int | None
    requests_limit: int | None
    tokens_left: int | None
    tokens_limit: int | None

    @computed_field
    def requests_window(self) -> Window | None:  # None: the provider does not document it
        found = WINDOWS.get(self.provider)
        return found.requests if found else None

    @computed_field
    def tokens_window(self) -> Window | None:
        found = WINDOWS.get(self.provider)
        return found.tokens if found else None


@router.get("/rate-limits")
async def show(request: Request) -> list[ModelLimits]:
    # Longer than usual, because it reads every call of a day: 0.5 seconds for 140,000 calls
    # (measured on a laptop on 2026-12-30).
    async with database(request, seconds=15) as connection:
        rows = await connection.fetch(LIMITS, request.state.login.workspace)
    return [ModelLimits(**row) for row in rows]
