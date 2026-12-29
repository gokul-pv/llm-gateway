"""What the calls of a customer cost and how they went, for the dashboard.

A call belongs to the day on which it started, in UTC, like the month of a cap.
"""

from datetime import date, timedelta
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel

from backend.control.sessions import database

router = APIRouter()
Period = Literal["today", "week", "month", "last-month"]

# One statement, so that all sums are of the same moment: the costs of all apps add up to the total,
# also while calls are running.
# An error is a refusal, a failed call or one that nobody finished. 499 is not: the app left.
USAGE = """
WITH period AS (
    SELECT today, CASE $2
        WHEN 'today' THEN today
        WHEN 'week' THEN today - 6
        WHEN 'month' THEN this_month()
        ELSE (this_month() - interval '1 month')::date
    END AS first, CASE $2 WHEN 'last-month' THEN this_month() - 1 ELSE today END AS last
    FROM (SELECT (now() AT TIME ZONE 'UTC')::date AS today) t
), found AS (
    SELECT id, (created_at AT TIME ZONE 'UTC')::date AS day, gateway_key_id, provider, model,
        status, delay_ms, charged_nanos, input_tokens, output_tokens,
        status >= 400 AND status <> 499
            OR status IS NULL AND charged_nanos IS NOT NULL AS failed
    FROM calls c, period
    WHERE workspace_id = $1 AND created_at >= first::timestamp AT TIME ZONE 'UTC'
        AND created_at < (last + 1)::timestamp AT TIME ZONE 'UTC'
), sums AS (
    SELECT grouping(day, gateway_key_id, provider, status) AS kind,
        day, gateway_key_id, provider, model, status, count(id) AS calls,
        count(id) FILTER (WHERE charged_nanos IS NULL) AS running,
        count(id) FILTER (WHERE failed) AS errors,
        coalesce(sum(charged_nanos), 0)::bigint AS cost_nanos,
        coalesce(sum(input_tokens), 0) AS input_tokens,
        coalesce(sum(output_tokens), 0) AS output_tokens
    FROM found
    GROUP BY GROUPING SETS ((), (day), (gateway_key_id), (provider, model), (status))
), delays AS (
    -- Apart from the sums, because each grouping here sorts all calls again.
    SELECT grouping(provider) = 1 AS of_all, provider, model,
        percentile_disc(0.5) WITHIN GROUP (ORDER BY delay_ms) AS median_ms,
        percentile_disc(0.95) WITHIN GROUP (ORDER BY delay_ms) AS p95_ms
    FROM found WHERE status = 200
    GROUP BY GROUPING SETS ((), (provider, model))
)
SELECT s.*, d.median_ms, d.p95_ms, g.name, g.cancelled_at IS NOT NULL AS cancelled, first, last
FROM period CROSS JOIN sums s
    LEFT JOIN delays d ON CASE s.kind WHEN 15 THEN d.of_all
        WHEN 13 THEN NOT d.of_all AND d.provider = s.provider AND d.model = s.model END
    LEFT JOIN gateway_keys g ON g.id = s.gateway_key_id AND g.workspace_id = $1
ORDER BY cost_nanos DESC, calls DESC, day, name, provider, model, status
"""
# What Postgres says about each kind of sum: a bit is 1 if the sum is over all values of it.
ALL, DAY, APP, MODEL, STATUS = 0b1111, 0b0111, 0b1011, 0b1101, 0b1110


class Sums(BaseModel):
    calls: int
    errors: int
    cost_nanos: int


class Total(Sums):
    running: int  # no cost yet
    input_tokens: int
    output_tokens: int
    median_ms: int | None  # of calls that went well, until the first piece of the answer
    p95_ms: int | None


class Day(Sums):
    day: date


class AppSums(Sums):
    id: UUID | None  # None: a call from before we wrote down the app
    name: str | None
    cancelled: bool


class ModelSums(Sums):
    provider: str | None  # None: the app asked for one that does not exist
    model: str | None  # None: refused before we knew that there is such a model
    median_ms: int | None


class StatusSums(BaseModel):
    status: int | None  # None: running, or nobody finished it
    calls: int


class Usage(BaseModel):
    first: date
    last: date
    total: Total
    days: list[Day]  # each day of the period, the first one first
    apps: list[AppSums]  # the most expensive one first, like the models
    models: list[ModelSums]
    statuses: list[StatusSums]


def read_usage(rows: list[asyncpg.Record]) -> Usage:
    kinds: dict[int, list[asyncpg.Record]] = {
        kind: [row for row in rows if row["kind"] == kind]
        for kind in (ALL, DAY, APP, MODEL, STATUS)
    }
    (total,) = kinds[ALL]  # this sum is there also without any call
    first, last = total["first"], total["last"]
    days = {row["day"]: Day(**row) for row in kinds[DAY]}
    every = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    return Usage(
        first=first,
        last=last,
        total=Total(**total),
        days=[days.get(day) or Day(day=day, calls=0, errors=0, cost_nanos=0) for day in every],
        apps=[AppSums(id=row["gateway_key_id"], **row) for row in kinds[APP]],
        models=[ModelSums(**row) for row in kinds[MODEL]],
        statuses=[StatusSums(**row) for row in kinds[STATUS]],
    )


@router.get("/usage")
async def show(request: Request, period: Period = "month") -> Usage:
    # Longer than usual: a million calls take about 2 seconds, measured on a laptop on 2026-12-29.
    async with database(request, seconds=15) as connection:
        rows = await connection.fetch(USAGE, request.state.login.workspace, period)
    return read_usage(rows)
