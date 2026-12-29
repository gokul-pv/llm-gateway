"""Caps start again each month, and a call that nobody finished is charged in full.

The database has the clock. A test sets it by replacing the function this_month().
"""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from datetime import date

import asyncpg
import pytest
from alembic import command

from backend.gateway import ledger as ledger_module
from backend.gateway.ledger import GIVE_UP, Ledger, Result
from backend.migrations.run import config
from backend.tests.customer import Customer, add_customer, query
from backend.tests.database import check_books
from backend.tests.test_ledger import app_of

WAITING = """
SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a USING (pid)
WHERE NOT l.granted AND a.datname = current_database()
"""
DECEMBER, JANUARY = date(2026, 12, 1), date(2027, 1, 1)


def set_clock(url: str, month: date) -> None:
    query(
        url,
        "CREATE OR REPLACE FUNCTION this_month() RETURNS date LANGUAGE sql STABLE "
        f"RETURN '{month:%Y-%m-%d}'::date",
    )


class Book:
    """One customer with a cap of 100, and calls of 60."""

    def __init__(self, url: str, pool: asyncpg.Pool, customer: Customer):
        self.url, self.pool, self.customer, self.ledger = url, pool, customer, Ledger(pool)
        self.app = app_of(url, customer)

    async def start(self, amount: int = 60):
        key = self.customer.provider_key
        return await self.ledger.reserve(self.app, key, "openai", "m", amount)

    async def sums(self) -> tuple:
        row = await self.pool.fetchrow("SELECT month, spent_nanos, reserved_nanos FROM budgets")
        return tuple(row)

    async def clock(self, month: date) -> None:
        await asyncio.to_thread(set_clock, self.url, month)

    async def age(self, minutes: int) -> None:
        await self.pool.execute(
            "UPDATE calls SET created_at = now() - $1 * interval '1 minute'", minutes
        )


@pytest.fixture
def prepared(database_url) -> tuple[str, Customer]:
    command.upgrade(config(database_url), "head")
    set_clock(database_url, DECEMBER)
    customer = add_customer(database_url, cap=100)
    return database_url, customer


@contextlib.asynccontextmanager
async def book_of(prepared) -> AsyncIterator[Book]:
    url, customer = prepared
    async with asyncpg.create_pool(url, min_size=1) as pool:
        yield await asyncio.to_thread(Book, url, pool, customer)
    await asyncio.to_thread(check_books, url)


async def test_a_full_cap_accepts_calls_again_on_the_first_of_the_month(prepared):
    async with book_of(prepared) as book:
        first = await book.start()
        await book.ledger.settle(first, Result(200, 1, 60))
        assert await book.start() is None
        await book.clock(JANUARY)
        assert await book.start()
        assert await book.start() is None  # the new month has a cap too
        assert await book.sums() == (JANUARY, 0, 60)


async def test_a_call_over_midnight_belongs_to_the_month_in_which_it_started(prepared):
    async with book_of(prepared) as book:
        old = await book.start()
        await book.clock(JANUARY)
        new = await book.start()
        await book.ledger.settle(old, Result(200, 1, 50))
        assert await book.sums() == (JANUARY, 0, 60)
        await book.ledger.settle(new, Result(200, 1, 40))
        assert await book.sums() == (JANUARY, 40, 0)
        found = await book.pool.fetch("SELECT month, charged_nanos FROM calls ORDER BY month")
        assert [tuple(row) for row in found] == [(DECEMBER, 50), (JANUARY, 40)]


async def test_a_call_over_midnight_without_a_new_one_stays_in_the_old_month(prepared):
    async with book_of(prepared) as book:
        old = await book.start()
        await book.clock(JANUARY)
        await book.ledger.settle(old, Result(200, 1, 50))
        assert await book.sums() == (DECEMBER, 50, 0)
        assert await book.start(100)
        assert await book.sums() == (JANUARY, 0, 100)


async def test_calls_at_the_moment_of_the_change_cannot_pass_either_cap(prepared):
    async with book_of(prepared) as book:
        before = asyncio.gather(*(book.start(10) for _ in range(40)))
        await book.clock(JANUARY)
        after = asyncio.gather(*(book.start(10) for _ in range(40)))
        await asyncio.gather(before, after)
        found = await book.pool.fetch("SELECT month, sum(amount_nanos) FROM calls GROUP BY month")
        assert all(total <= 100 for _, total in found)
        assert dict(found)[JANUARY] == 100


async def test_a_clock_that_is_behind_does_not_open_the_old_month_again(prepared):
    """A call can wait for the budget over midnight. Its own idea of the month is then old."""
    async with book_of(prepared) as book:
        await book.clock(JANUARY)
        await book.start()
        await book.clock(DECEMBER)
        assert await book.start() is None
        assert await book.start(40)
        assert await book.sums() == (JANUARY, 0, 100)


async def test_a_call_that_nobody_finished_is_charged_in_full(prepared):
    async with book_of(prepared) as book:
        await book.start()
        await book.age(14)
        assert await book.pool.fetchval(GIVE_UP, 900.0) == 0
        await book.age(16)
        assert await book.pool.fetchval(GIVE_UP, 900.0) == 1
        assert await book.pool.fetchval(GIVE_UP, 900.0) == 0
        assert await book.sums() == (DECEMBER, 60, 0)
        assert await book.pool.fetchval("SELECT status FROM calls") is None


@pytest.mark.parametrize("cost", [0, 10, 90, None])
async def test_a_slow_call_that_was_given_up_still_gets_its_real_cost(prepared, cost):
    async with book_of(prepared) as book:
        slow = await book.start()
        await book.age(16)
        await book.pool.fetchval(GIVE_UP, 900.0)
        for each in (cost, 77):  # a second end changes nothing
            await book.ledger.settle(slow, Result(200, 1, each))
        assert await book.sums() == (DECEMBER, 60 if cost is None else cost, 0)


async def test_an_old_call_of_the_last_month_is_not_charged_to_this_one(prepared):
    async with book_of(prepared) as book:
        await book.start()
        await book.clock(JANUARY)
        await book.start(30)
        await book.age(16)
        assert await book.pool.fetchval(GIVE_UP, 900.0) == 2
        assert await book.sums() == (JANUARY, 30, 0)


async def test_giving_up_and_settling_at_the_same_moment_keep_the_books(prepared):
    async with book_of(prepared) as book:
        calls = [await book.start(1) for _ in range(60)]
        await book.age(16)
        await asyncio.gather(
            *(book.ledger.settle(call, Result(200, 1, 1)) for call in calls),
            *(book.pool.fetchval(GIVE_UP, 900.0) for _ in range(5)),
        )
        assert await book.sums() == (DECEMBER, 60, 0)


async def test_a_call_that_ends_while_it_is_being_given_up_is_counted_once(prepared):
    """The end of the call waits until giving up is complete, and then sees what it did."""
    async with book_of(prepared) as book:
        slow = await book.start(30)
        await book.age(16)
        await book.start(60)
        async with book.pool.acquire() as other:
            change = other.transaction()
            await change.start()
            assert await other.fetchval(GIVE_UP, 900.0) == 1
            end = asyncio.create_task(book.ledger.settle(slow, Result(200, 1, 10)))
            deadline = time.monotonic() + 4
            while not await other.fetchval(WAITING):
                assert time.monotonic() < deadline, "the end of the call did not wait"
                await asyncio.sleep(0.01)
            await change.commit()
            await end
        assert await book.sums() == (DECEMBER, 10, 60)


async def test_only_one_gateway_at_a_time_gives_calls_up(prepared):
    """Two could each wait for a budget that the other one has."""
    async with book_of(prepared) as book:
        await book.start()
        await book.age(16)
        async with book.pool.acquire() as other, other.transaction():
            await other.execute("SELECT pg_advisory_xact_lock(hashtext('give up calls'))")
            assert await book.pool.fetchval(GIVE_UP, 900.0) == 0
        assert await book.pool.fetchval(GIVE_UP, 900.0) == 1


async def test_looking_for_unfinished_calls_goes_on_after_an_error(monkeypatch, caplog):
    monkeypatch.setattr(ledger_module.limits, "LOOK_AGAIN_SECONDS", 0)
    twice = asyncio.Event()

    class Gone:
        times = 0

        async def fetchval(self, *_):
            self.times += 1
            if self.times == 2:
                twice.set()
            raise ConnectionError("planted text")

    looking = asyncio.create_task(Ledger(Gone()).give_up_forever())  # type: ignore[arg-type]
    await asyncio.wait_for(twice.wait(), 5)
    looking.cancel()
    assert "could not look for unfinished calls: ConnectionError" in caplog.text
    assert "planted" not in caplog.text
