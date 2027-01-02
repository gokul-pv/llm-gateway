"""A spending cap that holds: reserve first, settle after.

Before a call, the most it could cost is reserved. If that does not fit under the cap, the
call is refused. Afterwards the real cost replaces the reservation. If the real cost never
becomes known, the whole reservation is charged. A cap starts again each calendar month (UTC), and
a call belongs to the month in which it started.

The same rules were tested in experiments/cap. Money is a whole number of nano-dollars
(billionths of a dollar), because floating-point numbers cannot store 0.1 exactly.
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple
from uuid import UUID

import asyncpg

from backend.gateway import limits

log = logging.getLogger(__name__)

DATABASE_LIMIT = 5.0  # seconds

# Before the control API deletes an account, it stops new calls and waits for whoever is settling.
# A starting call locks the budget and then the workspace, settling locks the call and then the
# budget, and the deletion needs all of them. Without this they could wait for each other.
# RESERVE and START_FREE hold the same lock together, before any row. Whoever wants it alone gets
# it in turn, so new calls cannot keep the deletion waiting.
STOP_NEW_CALLS = "SELECT pg_advisory_xact_lock(hashtextextended($1::uuid::text, 0))"
# A statement of its own, after the one above, so that it also sees the calls that began before it.
WAIT_FOR_SETTLING = "SELECT id FROM calls WHERE workspace_id = $1 AND status IS NULL FOR UPDATE"

# One statement, so the check and the reservation cannot be separated. Postgres locks the
# budget row; a second call waits, then checks the updated numbers. The first call of a new month
# empties the budget. A call that began to wait before midnight finds the new month and uses it.
RESERVE = """
WITH allowed AS (
    UPDATE budgets SET
        reserved_nanos = CASE WHEN month < this_month() THEN 0 ELSE reserved_nanos END + $2,
        spent_nanos = CASE WHEN month < this_month() THEN 0 ELSE spent_nanos END,
        month = greatest(month, this_month())
    WHERE provider_key_id = $1 AND $2 <= cap_nanos
        - CASE WHEN month < this_month() THEN 0 ELSE spent_nanos + reserved_nanos END
        AND (SELECT pg_advisory_xact_lock_shared(hashtextextended($7::uuid::text, 0))) IS NOT NULL
    RETURNING provider_key_id, workspace_id, month
)
INSERT INTO calls (
    provider_key_id, workspace_id, amount_nanos, month, gateway_key_id, provider, model, backup_of
)
SELECT provider_key_id, workspace_id, $2, month, $3, $4, $5, $6 FROM allowed
RETURNING id
"""

# Only while the key is still marked free. The lock waits for somebody who is changing that, so a
# key that is already paid cannot start a call without a reservation. The name of the model is
# the caller's text, so it is stored only if we have a price for it.
START_FREE = """
INSERT INTO calls (
    provider_key_id, workspace_id, amount_nanos, gateway_key_id, provider, model, backup_of
)
SELECT k.id, k.workspace_id, 0, $2, k.provider, (
    SELECT model FROM current_prices p WHERE p.provider = k.provider AND model = $3 LIMIT 1
), $4
FROM provider_keys k
WHERE k.id = $1 AND k.free AND k.encrypted_key IS NOT NULL
    AND (SELECT pg_advisory_xact_lock_shared(hashtextextended($5::uuid::text, 0))) IS NOT NULL
FOR SHARE OF k
RETURNING id
"""

# Nothing was sent, so there is nothing to settle.
REFUSED = """
INSERT INTO calls (
    workspace_id, gateway_key_id, provider, model, status, delay_ms, total_ms, amount_nanos,
    charged_nanos
)
VALUES ($1, $2, $3, $4, $5, $6, $6, 0, 0)
"""

# Only a call without an end can be settled, so settling twice changes nothing. The record and the
# budget change together. The real cost counts in full, also when it is higher than the reservation.
# A call that was given up (see GIVE_UP) and ends after all gets its real cost here.
# After a new month has begun in the budget, only the record changes: that cap was never exceeded.
SETTLE = """
WITH before AS (
    SELECT id, charged_nanos FROM calls WHERE id = $1 AND status IS NULL FOR UPDATE
), done AS (
    UPDATE calls c SET charged_nanos = coalesce($2::bigint, amount_nanos),
        status = $3, delay_ms = $4, model = coalesce(model, $5),
        input_tokens = $6, output_tokens = $7, cached_tokens = $8, thinking_tokens = $9,
        requests_left = $10, requests_limit = $11, tokens_left = $12, tokens_limit = $13,
        total_ms = $14
    FROM before WHERE c.id = before.id
    RETURNING c.provider_key_id, c.month, c.charged_nanos - coalesce(before.charged_nanos, 0)
        AS more, CASE WHEN before.charged_nanos IS NULL THEN amount_nanos ELSE 0 END AS held
)
UPDATE budgets b
SET reserved_nanos = b.reserved_nanos - done.held, spent_nanos = b.spent_nanos + done.more
FROM done WHERE b.provider_key_id = done.provider_key_id AND b.month = done.month
"""

# A gateway that stopped in the middle of a call left its reservation open. After a while the whole
# reservation is charged, because the provider may have charged it too. The record keeps no status.
# Only one gateway at a time does this, so that two cannot wait for each other's budgets.
GIVE_UP = """
WITH late AS (
    SELECT id FROM calls
    WHERE charged_nanos IS NULL AND created_at < now() - $1 * interval '1 second'
        AND (SELECT pg_try_advisory_xact_lock(hashtext('give up calls')))
    LIMIT 1000 FOR UPDATE SKIP LOCKED
), done AS (
    UPDATE calls c SET charged_nanos = amount_nanos FROM late WHERE c.id = late.id
    RETURNING c.provider_key_id, c.month, c.amount_nanos
), sums AS (
    SELECT provider_key_id, month, sum(amount_nanos)::bigint AS nanos FROM done GROUP BY 1, 2
), charged AS (
    UPDATE budgets b
    SET reserved_nanos = b.reserved_nanos - nanos, spent_nanos = b.spent_nanos + nanos
    FROM sums WHERE b.provider_key_id = sums.provider_key_id AND b.month = sums.month
)
SELECT count(*) FROM done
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
    total_ms: int | None = None


class Rates(NamedTuple):
    """Nano-dollars for a million tokens."""

    input: int
    output: int
    cached: int | None = None  # read from the provider's cache. None: the same as other input
    written: int | None = None  # also kept in the provider's cache. None: the same as other input
    above: int = 0  # these rates count for a request with more input tokens than this

    @property
    def dearest_input(self) -> int:
        return max(self.input, self.cached or 0, self.written or 0)


@dataclass(frozen=True)
class Price:
    """One step for most models. Some cost more, and then for all tokens, if the input is long."""

    steps: tuple[Rates, ...]  # the lowest first, and it begins at 0

    def most(self, most_input: int, most_output: int) -> int:
        """The most that a call can cost, whatever the provider's cache does."""
        return max(
            in_nanos(most_input * step.dearest_input + most_output * step.output)
            for step in self.steps
            if step.above == 0 or step.above < most_input
        )

    def cost(self, input: int, output: int, cached: int = 0, written: int | None = None) -> int:
        """`input` includes the other two. None: the provider did not say what it wrote."""
        rates = [step for step in self.steps if step.above == 0 or step.above < input][-1]
        if written is None:
            written = input - cached if rates.written is not None else 0
        plain = input - cached - written
        if plain < 0:  # these numbers cannot be right, so we do not give a discount for them
            return in_nanos(input * rates.dearest_input + output * rates.output)
        total = plain * rates.input + output * rates.output
        total += cached * (rates.input if rates.cached is None else rates.cached)
        total += written * (rates.input if rates.written is None else rates.written)
        return in_nanos(total)


def in_nanos(millionths: int) -> int:
    """Rounded up to a whole nano-dollar."""
    return -(-millionths // 1_000_000)


class Ledger:
    def __init__(self, pool: asyncpg.Pool, gave_up: Callable[[int], None] = lambda _: None):
        self.pool = pool
        self.gave_up = gave_up  # hears how many calls were charged in full
        self.settling: set[asyncio.Task] = set()

    async def reserve(
        self,
        app: App,
        provider_key: UUID,
        provider: str,
        model: str,
        amount: int,
        backup_of: UUID | None = None,
    ) -> UUID | None:
        return await self.pool.fetchval(
            RESERVE, provider_key, amount, app.id, provider, model, backup_of, app.workspace
        )

    async def start_free(
        self, app: App, provider_key: UUID, model: str, backup_of: UUID | None = None
    ) -> UUID | None:
        return await self.pool.fetchval(
            START_FREE, provider_key, app.id, model, backup_of, app.workspace
        )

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

    async def give_up_forever(self) -> None:
        """Charge calls that nobody finished. Runs as long as the gateway."""
        while True:
            try:
                async with asyncio.timeout(DATABASE_LIMIT):
                    found = await self.pool.fetchval(GIVE_UP, limits.GIVE_UP_SECONDS)
                if found:
                    log.warning("charged %s calls that nobody finished", found)
                    self.gave_up(found)
            except Exception as problem:  # the next round tries again
                log.error("could not look for unfinished calls: %s", type(problem).__name__)
            await asyncio.sleep(limits.LOOK_AGAIN_SECONDS)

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
        tokens = (r.input_tokens, r.output_tokens, r.cached_tokens, r.thinking_tokens)
        values = (call, r.cost, r.status, r.delay_ms, r.model, *tokens, *r.limits, r.total_ms)
        try:
            # With a limit, or a hanging database would hold back an answer already paid for.
            async with asyncio.timeout(DATABASE_LIMIT):
                try:
                    await self.pool.execute(SETTLE, *values)
                except asyncpg.CheckViolationError:
                    # The call was given up at this very moment. Postgres checked "not below zero"
                    # with the budget from before that. Now the change is complete.
                    await self.pool.execute(SETTLE, *values)
        except Exception as problem:
            # The row stays open and its reservation still counts against the cap. With the cost
            # in the log, a person can correct it, also when it was higher than the reservation.
            log.error("could not settle %s, cost %s: %s", call, r.cost, type(problem).__name__)
