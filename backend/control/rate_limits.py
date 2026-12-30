"""How close each model came to the limits of its provider in the last day.

What is used and left are the provider's own numbers, because calls outside the gateway count too.
Most providers send none. Then the user can copy the limits from the provider's page, and we compare
them with our own count.
"""

from datetime import datetime
from typing import Annotated, Literal, NamedTuple
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from backend.control.audit import record
from backend.control.body import read
from backend.control.fallbacks import FullName
from backend.control.sessions import Login, database

router = APIRouter()
Window = Literal["minute", "day"]


class Windows(NamedTuple):
    requests: Window
    tokens: Window


# Only what a provider's documents say. Anything else would be a guess that looks like a fact.
# Groq: https://console.groq.com/docs/rate-limits (checked 2026-12-29)
WINDOWS = {"groq": Windows(requests="day", tokens="minute")}

# A call that was never sent has no provider key, so it does not count here.
# Gemini counts only input for its tokens a minute, and its day begins at midnight in California:
# https://aistudio.google.com/docs/rate-limits (checked 2026-12-30)
# For the others, a day is the last 24 hours.
LIMITS = """
WITH recent AS (
    SELECT provider_key_id, provider, model, created_at, input_tokens, output_tokens,
        requests_left, requests_limit, tokens_left, tokens_limit
    FROM calls
    WHERE workspace_id = $1 AND created_at > now() - interval '1 day'
        AND provider_key_id IS NOT NULL AND model IS NOT NULL
), minutes AS (
    SELECT provider_key_id, provider, model, count(*) AS calls,
        coalesce(sum(input_tokens), 0) + coalesce(sum(output_tokens), 0) AS tokens,
        coalesce(sum(input_tokens), 0)
            + coalesce(sum(output_tokens) FILTER (WHERE provider <> 'gemini'), 0) AS limited,
        count(*) FILTER (WHERE provider <> 'gemini'
            OR created_at >= date_trunc('day', now(), 'America/Los_Angeles')) AS today
    FROM recent GROUP BY provider_key_id, provider, model, date_trunc('minute', created_at)
), highest AS (
    SELECT provider_key_id, provider, model, max(calls) AS most_calls, max(tokens) AS most_tokens,
        max(limited) AS most_limited_tokens, sum(today)::bigint AS calls_today
    FROM minutes GROUP BY provider_key_id, provider, model
), said AS (
    SELECT DISTINCT ON (provider_key_id, model) provider_key_id, model, created_at AS at,
        requests_left, requests_limit, tokens_left, tokens_limit
    FROM recent WHERE requests_limit IS NOT NULL OR tokens_limit IS NOT NULL
    ORDER BY provider_key_id, model, created_at DESC
), called AS (
    SELECT h.*, s.at, s.requests_left, s.requests_limit, s.tokens_left, s.tokens_limit
    FROM highest h
        JOIN provider_keys k ON k.id = h.provider_key_id AND k.workspace_id = $1
            AND k.encrypted_key IS NOT NULL
        LEFT JOIN said s ON s.provider_key_id = h.provider_key_id AND s.model = h.model
), own AS (
    SELECT id, split_part(model, '/', 1) AS provider,
        substr(model, strpos(model, '/') + 1) AS model,
        calls_a_minute, tokens_a_minute, calls_a_day
    FROM current_own_limits WHERE workspace_id = $1
)
SELECT provider, model, coalesce(most_calls, 0) AS most_calls,
    coalesce(most_tokens, 0) AS most_tokens, at,
    requests_left, requests_limit, tokens_left, tokens_limit,
    coalesce(most_limited_tokens, 0) AS most_limited_tokens,
    coalesce(calls_today, 0) AS calls_today,
    own.id AS own_limits, calls_a_minute, tokens_a_minute, calls_a_day
FROM called FULL JOIN own USING (provider, model)
ORDER BY provider, model
"""

REMOVE = """
INSERT INTO own_limits (workspace_id, model)
SELECT workspace_id, model FROM current_own_limits WHERE id = $1 AND workspace_id = $2
RETURNING true
"""

HELP = (
    'Send "model" as provider/model and at least one of "calls_a_minute", "tokens_a_minute" and '
    '"calls_a_day": whole numbers from 1. Leave out a limit that does not exist.'
)
Most = Annotated[int, Field(ge=1, le=10**12)]


class OwnLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    model: FullName
    calls_a_minute: Most | None = None
    tokens_a_minute: Most | None = None
    calls_a_day: Most | None = None

    @model_validator(mode="after")
    def has_one(self) -> "OwnLimits":
        if not (self.calls_a_minute or self.tokens_a_minute or self.calls_a_day):
            raise ValueError("there is no limit in it")
        return self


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
    # Our own count, to compare with what the user entered.
    calls_today: int
    most_limited_tokens: int  # in one minute, and only those that the provider limits
    own_limits: UUID | None  # None: the user entered nothing
    calls_a_minute: int | None
    tokens_a_minute: int | None
    calls_a_day: int | None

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


@router.post("/own-limits", status_code=201)
async def add(request: Request) -> dict[str, UUID]:
    """New limits of a model take the place of the old ones. They only show, and stop no call."""
    login: Login = request.state.login
    asked = await read(request, OwnLimits, HELP)
    async with database(request) as connection:
        made = await connection.fetchval(
            "INSERT INTO own_limits "
            "(workspace_id, model, calls_a_minute, tokens_a_minute, calls_a_day) "
            "VALUES ($1, $2, $3, $4, $5) RETURNING id",
            login.workspace,
            *asked.model_dump().values(),
        )
        await record(connection, login, "own_limits_set", made)
    return {"id": made}


@router.post("/own-limits/{limits_id}/remove", status_code=204)
async def remove(request: Request, limits_id: UUID) -> None:
    login: Login = request.state.login
    async with database(request) as connection:
        found = await connection.fetchval(REMOVE, limits_id, login.workspace)
        if found:
            await record(connection, login, "own_limits_removed", limits_id)
    if not found:
        raise HTTPException(404, "There are no such limits.")
