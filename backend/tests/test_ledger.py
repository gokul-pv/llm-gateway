import asyncio

import asyncpg
import pytest
from alembic import command

from backend.gateway import ledger as ledger_module
from backend.gateway.ledger import Ledger, Price
from backend.migrations.run import config
from backend.tests.customer import add_customer, budget


def test_price_is_exact_and_rounds_up():
    # $0.0375 for a million tokens is 37.5 nano-dollars a token.
    assert Price(37_500_000, 0).cost(2, 0) == 75
    assert Price(37_500_000, 0).cost(1, 0) == 38


def test_settling_twice_charges_once(database_url):
    command.upgrade(config(database_url), "head")
    customer = add_customer(database_url, cap=100)

    async def use() -> None:
        async with asyncpg.create_pool(database_url, min_size=1) as pool:
            ledger = Ledger(pool)
            first = await ledger.reserve(customer.provider_key, 60)
            assert first
            assert await ledger.reserve(customer.provider_key, 60) is None
            await ledger.settle(first, 10)
            await ledger.settle(first, 10)

    asyncio.run(use())
    after = budget(database_url, customer)
    assert (after["spent_nanos"], after["reserved_nanos"]) == (10, 0)


def test_a_hanging_database_does_not_hold_the_answer_back(database_url, monkeypatch):
    monkeypatch.setattr(ledger_module, "DATABASE_LIMIT", 0.2)
    command.upgrade(config(database_url), "head")
    customer = add_customer(database_url, cap=100)

    async def use() -> None:
        async with asyncpg.create_pool(database_url, min_size=2) as pool:
            ledger = Ledger(pool)
            reservation = await ledger.reserve(customer.provider_key, 60)
            assert reservation
            async with pool.acquire() as other, other.transaction():
                await other.execute("SELECT * FROM budgets FOR UPDATE")
                try:
                    async with asyncio.timeout(3):
                        await ledger.settle(reservation, 10)
                except TimeoutError:
                    pytest.fail("settling waited for the database without a limit")

    asyncio.run(use())
    after = budget(database_url, customer)
    assert (after["spent_nanos"], after["reserved_nanos"]) == (0, 60)
