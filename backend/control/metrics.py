"""Is it working now? Calls and tokens in short steps of time, up to this moment."""

from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel

from backend.control.sessions import database

router = APIRouter()
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)
Period = Literal["30m", "6h", "24h", "7d"]
# How long a step is, and how many there are. The last one is still running.
STEPS: dict[Period, tuple[timedelta, int]] = {
    "30m": (MINUTE, 30),
    "6h": (10 * MINUTE, 36),
    "24h": (30 * MINUTE, 48),
    "7d": (6 * HOUR, 28),
}

# Steps begin at round times in UTC. So a call stays in its step when the page asks again.
NOW = "SELECT date_bin($1, now(), '2000-01-01Z')"
METRICS = """
WITH found AS (
    SELECT date_bin($2, created_at, '2000-01-01Z') AS at, provider, model, status,
        status IS NULL AND charged_nanos IS NULL AS running, input_tokens, output_tokens
    FROM calls
    WHERE workspace_id = $1 AND created_at >= $3 AND created_at < $4
        AND ($5::uuid IS NULL OR gateway_key_id = $5)
        AND ($6::text IS NULL OR provider || '/' || model = $6)
)
SELECT grouping(provider) = 1 AS by_status, at, provider, model, status, running,
    count(*) AS calls, coalesce(sum(input_tokens), 0) AS input_tokens,
    coalesce(sum(output_tokens), 0) AS output_tokens
FROM found GROUP BY GROUPING SETS ((at, status, running), (at, provider, model))
ORDER BY at, provider, model, status
"""


class StatusStep(BaseModel):
    at: datetime
    status: int | None  # None: running, or nobody finished it
    running: bool
    calls: int


class ModelStep(BaseModel):
    at: datetime
    provider: str
    model: str
    calls: int
    input_tokens: int
    output_tokens: int


class Metrics(BaseModel):
    step_seconds: int
    steps: list[datetime]  # when each step begins, also those without a call
    statuses: list[StatusStep]  # these two only have steps with a call
    models: list[ModelStep]  # without calls that were refused before we knew the model


@router.get("/metrics")
async def show(
    request: Request,
    period: Period = "30m",
    app: UUID | None = None,
    model: str | None = None,  # as an app writes it: "provider/model"
) -> Metrics:
    step, many = STEPS[period]
    # Longer than usual, because it reads every call of the period. A million calls in seven days
    # take 0.4 seconds (measured on a laptop on 2026-12-30).
    async with database(request, seconds=15) as connection:
        last = await connection.fetchval(NOW, step)
        steps = [last - n * step for n in reversed(range(many))]
        rows = await connection.fetch(
            METRICS, request.state.login.workspace, step, steps[0], last + step, app, model
        )
    return Metrics(
        step_seconds=int(step.total_seconds()),
        steps=steps,
        statuses=[StatusStep(**row) for row in rows if row["by_status"]],
        models=[ModelStep(**row) for row in rows if not row["by_status"] and row["model"]],
    )
