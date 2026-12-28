"""A spending cap that holds: reserve first, settle after.

Before a call, the most it could cost is reserved. If that does not fit under
the cap, the call is refused. After the call, the reservation is replaced with
the real cost. If the real cost never becomes known, the full reservation is
charged, so a mistake makes us stop early and never overspend.

Money is a whole number of nano-dollars (billionths of a dollar), because
fractions such as 0.1 cannot be stored exactly as floating-point numbers.

This file is the Postgres version, which the product would use. sqlite_ledger.py
follows the same rules and needs no server, so the tests can run anywhere.
"""

import contextlib
import json
from collections.abc import AsyncIterator

import asyncpg

from experiments.cap.sqlite_ledger import SqliteLedger

SCHEMA = """
CREATE TABLE IF NOT EXISTS budgets (
    key_id text PRIMARY KEY,
    cap_nanos bigint NOT NULL CHECK (cap_nanos >= 0),
    spent_nanos bigint NOT NULL DEFAULT 0 CHECK (spent_nanos >= 0),
    reserved_nanos bigint NOT NULL DEFAULT 0 CHECK (reserved_nanos >= 0)
);
CREATE TABLE IF NOT EXISTS reservations (
    request_id text PRIMARY KEY,
    key_id text NOT NULL REFERENCES budgets,
    amount_nanos bigint NOT NULL CHECK (amount_nanos >= 0),
    charged_nanos bigint,
    state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'settled', 'expired')),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS open_reservations ON reservations (created_at) WHERE state = 'open';
"""

# One statement, so the check and the reservation cannot be separated. Postgres
# locks the budget row; a second call waits, then checks the updated numbers.
RESERVE = """
WITH allowed AS (
    UPDATE budgets SET reserved_nanos = reserved_nanos + $3
    WHERE key_id = $1 AND spent_nanos + reserved_nanos + $3 <= cap_nanos
    RETURNING key_id
)
INSERT INTO reservations (request_id, key_id, amount_nanos)
SELECT $2, key_id, $3 FROM allowed
RETURNING request_id
"""

# Only an open reservation can be settled, so settling twice changes nothing.
SETTLE = """
WITH done AS (
    UPDATE reservations
    SET state = 'settled', charged_nanos = coalesce($2::bigint, amount_nanos)
    WHERE request_id = $1 AND state = 'open'
    RETURNING key_id, amount_nanos, charged_nanos
)
UPDATE budgets b
SET reserved_nanos = b.reserved_nanos - done.amount_nanos,
    spent_nanos = b.spent_nanos + done.charged_nanos
FROM done WHERE b.key_id = done.key_id
"""

# Calls whose gateway crashed are charged in full after a waiting time.
EXPIRE = """
WITH done AS (
    UPDATE reservations SET state = 'expired', charged_nanos = amount_nanos
    WHERE state = 'open' AND created_at < now() - make_interval(secs => $1)
    RETURNING key_id, amount_nanos
), totals AS (
    SELECT key_id, sum(amount_nanos)::bigint AS total FROM done GROUP BY key_id
)
UPDATE budgets b
SET reserved_nanos = b.reserved_nanos - totals.total, spent_nanos = b.spent_nanos + totals.total
FROM totals WHERE b.key_id = totals.key_id
"""


class PostgresLedger:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def reserve(self, key_id: str, request_id: str, amount_nanos: int) -> bool:
        return await self.pool.fetchval(RESERVE, key_id, request_id, amount_nanos) is not None

    async def settle(self, request_id: str, actual_nanos: int | None) -> None:
        """Charge the real cost, or the whole reservation when it is None."""
        await self.pool.execute(SETTLE, request_id, actual_nanos)

    async def expire(self, older_than_seconds: float) -> None:
        await self.pool.execute(EXPIRE, older_than_seconds)

    async def create(self, key_id: str, cap_nanos: int) -> None:
        await self.pool.execute(SCHEMA)
        sql = "INSERT INTO budgets (key_id, cap_nanos) VALUES ($1, $2)"
        await self.pool.execute(sql, key_id, cap_nanos)

    async def budget(self, key_id: str) -> dict:
        return dict(await self.pool.fetchrow("SELECT * FROM budgets WHERE key_id = $1", key_id))


@contextlib.asynccontextmanager
async def open_ledger(url: str) -> AsyncIterator[PostgresLedger | SqliteLedger]:
    if url.startswith("sqlite:"):
        yield SqliteLedger(url.removeprefix("sqlite:"))
        return
    async with asyncpg.create_pool(url, min_size=2, max_size=10) as pool:
        yield PostgresLedger(pool)


def most_it_can_cost(body: dict, max_output: int, input_nanos: int, output_nanos: int) -> int:
    """Upper limit for a text-only call.

    We assume a token covers at least one byte of text, so the number of bytes
    in the request is a safe upper limit for input tokens. This is generous
    (English is nearer four bytes per token) and does not cover images or audio.
    """
    input_limit = len(json.dumps(body, ensure_ascii=False).encode())
    return input_limit * input_nanos + max_output * output_nanos
