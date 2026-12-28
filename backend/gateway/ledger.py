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
INSERT INTO reservations (provider_key_id, workspace_id, amount_nanos)
SELECT provider_key_id, workspace_id, $2 FROM allowed
RETURNING id
"""

# Only an open reservation can be settled, so settling twice changes nothing.
SETTLE = """
WITH done AS (
    UPDATE reservations SET charged_nanos = coalesce($2::bigint, amount_nanos)
    WHERE id = $1 AND charged_nanos IS NULL
    RETURNING provider_key_id, amount_nanos, charged_nanos
)
UPDATE budgets b
SET reserved_nanos = b.reserved_nanos - done.amount_nanos,
    spent_nanos = b.spent_nanos + done.charged_nanos
FROM done WHERE b.provider_key_id = done.provider_key_id
"""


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

    async def reserve(self, provider_key: UUID, amount: int) -> UUID | None:
        return await self.pool.fetchval(RESERVE, provider_key, amount)

    async def settle(self, reservation: UUID, cost: int | None) -> None:
        """Charge the real cost, or the whole reservation when it is None."""
        task = asyncio.create_task(self._settle(reservation, cost))
        # Python can drop a running task that nothing refers to.
        self.settling.add(task)
        task.add_done_callback(self.settling.discard)
        # shield: finish the bookkeeping even if the caller has left.
        await asyncio.shield(task)

    async def _settle(self, reservation: UUID, cost: int | None) -> None:
        try:
            # With a limit, or a hanging database would hold back an answer already paid for.
            async with asyncio.timeout(DATABASE_LIMIT):
                await self.pool.execute(SETTLE, reservation, cost)
        except Exception as problem:
            # The reservation stays and still counts against the cap, so nothing is lost.
            log.error("could not settle %s: %s", reservation, type(problem).__name__)
