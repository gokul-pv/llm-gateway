import asyncio
from uuid import uuid4

import asyncpg
import pytest
from alembic import command

from backend.gateway import ledger as ledger_module
from backend.gateway.ledger import App, Ledger, Price, Rates, Result
from backend.migrations.run import config
from backend.tests.customer import Customer, add_customer, budget, query
from backend.tests.database import check_books


def test_price_is_exact_and_rounds_up():
    # $0.0375 for a million tokens is 37.5 nano-dollars a token.
    assert Price((Rates(37_500_000, 0),)).cost(2, 0) == 75
    assert Price((Rates(37_500_000, 0),)).cost(1, 0) == 38


def app_of(url: str, customer: Customer) -> App:
    sql = "SELECT id FROM gateway_keys WHERE workspace_id = $1"
    return App(query(url, sql, customer.workspace)["id"], customer.workspace)


def test_settling_twice_charges_once(database_url):
    command.upgrade(config(database_url), "head")
    customer = add_customer(database_url, cap=100)
    call = (app_of(database_url, customer), customer.provider_key, "openai", "m", 60)

    async def use() -> None:
        async with asyncpg.create_pool(database_url, min_size=1) as pool:
            ledger = Ledger(pool)
            first = await ledger.reserve(*call)
            assert first
            assert await ledger.reserve(*call) is None
            await ledger.settle(first, Result(200, 1, 10))
            assert await ledger.reserve(*call)  # a second settling could take this one's money
            await ledger.settle(first, Result(200, 1, 10))

    asyncio.run(use())
    after = budget(database_url, customer)
    assert (after["spent_nanos"], after["reserved_nanos"]) == (10, 60)


def test_a_hanging_database_does_not_hold_the_answer_back(database_url, monkeypatch):
    monkeypatch.setattr(ledger_module, "DATABASE_LIMIT", 0.2)
    command.upgrade(config(database_url), "head")
    customer = add_customer(database_url, cap=100)
    call = (app_of(database_url, customer), customer.provider_key, "openai", "m", 60)

    async def use() -> None:
        async with asyncpg.create_pool(database_url, min_size=2) as pool:
            ledger = Ledger(pool)
            reservation = await ledger.reserve(*call)
            assert reservation
            async with pool.acquire() as other, other.transaction():
                await other.execute("SELECT * FROM budgets FOR UPDATE")
                try:
                    async with asyncio.timeout(3):
                        await ledger.settle(reservation, Result(200, 1, 10))
                except TimeoutError:
                    pytest.fail("settling waited for the database without a limit")

    asyncio.run(use())
    after = budget(database_url, customer)
    assert (after["spent_nanos"], after["reserved_nanos"]) == (0, 60)
    check_books(database_url)


def test_the_real_cost_counts_also_when_it_is_higher_than_the_reservation(database_url):
    command.upgrade(config(database_url), "head")
    customer = add_customer(database_url, cap=100)
    call = (app_of(database_url, customer), customer.provider_key, "openai", "m")

    async def use() -> None:
        async with asyncpg.create_pool(database_url, min_size=1) as pool:
            ledger = Ledger(pool)
            first = await ledger.reserve(*call, 60)
            assert first
            await ledger.settle(first, Result(200, 1, 250))
            assert await ledger.reserve(*call, 1) is None  # the cap is passed, so nothing more

    asyncio.run(use())
    after = budget(database_url, customer)
    assert (after["spent_nanos"], after["reserved_nanos"]) == (250, 0)
    check_books(database_url)


async def test_a_cost_that_cannot_be_written_is_in_the_log(caplog):
    class Gone:
        async def execute(self, *_):
            raise ConnectionError("planted text")

    call = uuid4()
    await Ledger(Gone()).settle(call, Result(200, 1, 250))  # type: ignore[arg-type]
    assert f"could not settle {call}, cost 250" in caplog.text
    assert "planted" not in caplog.text
