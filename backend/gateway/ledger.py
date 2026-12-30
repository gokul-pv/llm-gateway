"""A spending cap that holds: reserve first, settle after.

Before a call, the most it could cost is reserved. If that does not fit under the cap, the
call is refused. Afterwards the real cost replaces the reservation. If the real cost never
becomes known, the whole reservation is charged.

The same rules were tested in experiments/cap. Money is a whole number of nano-dollars
(billionths of a dollar), because floating-point numbers cannot store 0.1 exactly.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import NamedTuple
from uuid import UUID

import asyncpg

log = logging.getLogger(__name__)

DATABASE_LIMIT = 5.0  # seconds

# One statement, so the check and the reservation cannot be separated. Postgres locks the
# budget row; a second call waits, then checks the updated numbers.
RESERVE = """
WITH allowed AS (
    UPDATE budgets SET reserved_nanos = reserved_nanos + $2
    WHERE provider_key_id = $1 AND spent_nanos + reserved_nanos + $2 <= cap_nanos
    RETURNING provider_key_id, workspace_id
)
INSERT INTO calls (
    provider_key_id, workspace_id, amount_nanos, gateway_key_id, provider, model
)
SELECT provider_key_id, workspace_id, $2, $3, $4, $5 FROM allowed
RETURNING id
"""

# Only while the key is still marked free. The lock waits for somebody who is changing that, so a
# key that is already paid cannot start a call without a reservation. The name of the model is
# the caller's text, so it is stored only if we have a price for it.
START_FREE = """
INSERT INTO calls (
    provider_key_id, workspace_id, amount_nanos, gateway_key_id, provider, model
)
SELECT k.id, k.workspace_id, 0, $2, k.provider, p.model
FROM provider_keys k LEFT JOIN prices p ON p.provider = k.provider AND p.model = $3
WHERE k.id = $1 AND k.free AND k.encrypted_key IS NOT NULL
FOR SHARE OF k
RETURNING id
"""

# Nothing was sent, so there is nothing to settle.
REFUSED = """
INSERT INTO calls (
    workspace_id, gateway_key_id, provider, model, status, delay_ms, amount_nanos, charged_nanos
)
VALUES ($1, $2, $3, $4, $5, $6, 0, 0)
"""

# Only an open call can be settled, so settling twice changes nothing. The record and the budget
# change together. The real cost counts in full, also when it is higher than the reservation.
SETTLE = """
WITH done AS (
    UPDATE calls SET charged_nanos = coalesce($2::bigint, amount_nanos),
        status = $3, delay_ms = $4, model = coalesce(model, $5),
        input_tokens = $6, output_tokens = $7, cached_tokens = $8, thinking_tokens = $9,
        requests_left = $10, requests_limit = $11, tokens_left = $12, tokens_limit = $13
    WHERE id = $1 AND charged_nanos IS NULL
    RETURNING provider_key_id, amount_nanos, charged_nanos
)
UPDATE budgets b
SET reserved_nanos = b.reserved_nanos - done.amount_nanos,
    spent_nanos = b.spent_nanos + done.charged_nanos
FROM done WHERE b.provider_key_id = done.provider_key_id
"""


@dataclass(frozen=True)
class App:
    """Who calls: a gateway key, and the workspace it belongs to."""

    id: UUID
    workspace: UUID


class Limits(NamedTuple):
    """What the provider said about its own limits. None: it did not say."""

    requests_left: int | None = None
    requests_limit: int | None = None
    tokens_left: int | None = None
    tokens_limit: int | None = None


NOT_SAID = Limits()


@dataclass
class Result:
    """How a call ended. Only numbers and the model's name, never a text."""

    status: int
    delay_ms: int
    cost: int | None  # None: unknown, so the whole reservation is charged
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    thinking_tokens: int | None = None
    limits: Limits = NOT_SAID


@dataclass(frozen=True)
class Price:
    """Nano-dollars for a million tokens."""

    input: int
    output: int

    def cost(self, input_tokens: int, output_tokens: int) -> int:
        """Rounded up to a whole nano-dollar."""
        return -(-(input_tokens * self.input + output_tokens * self.output) // 1_000_000)


class Ledger:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        self.settling: set[asyncio.Task] = set()

    async def reserve(
        self, app: App, provider_key: UUID, provider: str, model: str, amount: int
    ) -> UUID | None:
        return await self.pool.fetchval(RESERVE, provider_key, amount, app.id, provider, model)

    async def start_free(self, app: App, provider_key: UUID, model: str) -> UUID | None:
        return await self.pool.fetchval(START_FREE, provider_key, app.id, model)

    async def refused(
        self, app: App, provider: str | None, model: str | None, status: int, delay_ms: int
    ) -> None:
        try:
            async with asyncio.timeout(DATABASE_LIMIT):
                await self.pool.execute(
                    REFUSED, app.workspace, app.id, provider, model, status, delay_ms
                )
        except Exception as problem:
            # It cost nothing. The app still gets the real reason for the refusal.
            log.error("could not record a refused call: %s", type(problem).__name__)

    async def settle(self, call: UUID, result: Result) -> None:
        """Charge the cost and complete the record."""
        task = asyncio.create_task(self._settle(call, result))
        # Python can drop a running task that nothing refers to.
        self.settling.add(task)
        task.add_done_callback(self.settling.discard)
        # shield: finish the bookkeeping even if the caller has left.
        await asyncio.shield(task)

    async def _settle(self, call: UUID, result: Result) -> None:
        r = result
        try:
            # With a limit, or a hanging database would hold back an answer already paid for.
            async with asyncio.timeout(DATABASE_LIMIT):
                await self.pool.execute(
                    SETTLE,
                    call,
                    r.cost,
                    r.status,
                    r.delay_ms,
                    r.model,
                    r.input_tokens,
                    r.output_tokens,
                    r.cached_tokens,
                    r.thinking_tokens,
                    *r.limits,
                )
        except Exception as problem:
            # The row stays open and its reservation still counts against the cap. With the cost
            # in the log, a person can correct it, also when it was higher than the reservation.
            log.error("could not settle %s, cost %s: %s", call, r.cost, type(problem).__name__)
