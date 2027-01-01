"""How long does reserving money take in the product, with many apps and with one busy one?

    POSTGRES_SERVER=... uv run python -m experiments.cap.reserve LABEL >> FILE

One round, about 50 seconds: one line of JSON with every timing in milliseconds. It uses the
product's own ledger, tables and rules for rows, so the same file run in two checkouts compares two
versions.
Run them in turns, so that both see the same conditions. Nothing else may run meanwhile.

Calls start on a fixed schedule, whether or not earlier ones have finished, so waiting for one of
the gateway's ten connections or for the budget's row is included.
"""

import asyncio
import json
import os
import random
import sys
import time

import asyncpg
import uvloop

from backend.gateway.ledger import App, Ledger, Result
from backend.shared.service import open_pool
from backend.shared.settings import GatewaySettings, load_settings
from backend.tests.customer import Customer, add_customer, gateway_settings
from backend.tests.database import check_books, new_user, prepare
from experiments.common.processes import new_database, on_postgres

SECONDS, WARM_UP = 6, 1
CUSTOMERS = 100
CAP = 10**15
# name: calls per second, customers
LOADS = {
    "100 calls/s, 100 apps": (100, 100),
    "100 calls/s, one app": (100, 1),
    "200 calls/s, one app": (200, 1),
    "400 calls/s, 100 apps": (400, 100),
    "400 calls/s, one app": (400, 1),
}
# The table is not empty in real life: 100,000 old calls.
OLD_CALLS = """
INSERT INTO calls (provider_key_id, workspace_id, amount_nanos, charged_nanos, status, month)
SELECT id, workspace_id, 1, 1, 200, this_month() FROM provider_keys, generate_series(1, 1000)
"""
SPENT = "UPDATE budgets SET spent_nanos = 1000"


async def at_rate(ledger: Ledger, apps: list[tuple[App, Customer]], rate: int) -> dict:
    times: dict[str, list[float]] = {"reserve": [], "settle": []}
    begin = time.perf_counter() + 0.1

    async def one(number: int) -> None:
        due = begin + number / rate
        await asyncio.sleep(max(0, due - time.perf_counter()))
        app, who = apps[number % len(apps)]
        call = await ledger.reserve(app, who.provider_key, "openai", "m", 1000)
        reserved = time.perf_counter()
        assert call
        await asyncio.sleep(random.uniform(0.05, 0.25))  # the provider answers
        answered = time.perf_counter()
        await ledger.settle(call, Result(200, 1, 400))
        if number >= rate * WARM_UP:
            times["reserve"].append(round((reserved - due) * 1000, 2))
            times["settle"].append(round((time.perf_counter() - answered) * 1000, 2))

    await asyncio.gather(*(one(number) for number in range(rate * SECONDS)))
    return times


async def most_per_second(ledger: Ledger, app: App, who: Customer) -> int:
    """20 callers use one key as fast as they can: reserve, then settle at once."""
    done, end = 0, time.perf_counter() + 4

    async def caller() -> None:
        nonlocal done
        while time.perf_counter() < end:
            call = await ledger.reserve(app, who.provider_key, "openai", "m", 1000)
            assert call
            await ledger.settle(call, Result(200, 1, 400))
            done += 1

    await asyncio.gather(*(caller() for _ in range(20)))
    return round(done / 4)


async def measure(owner_url: str, ours: str, customers: list[Customer]) -> dict:
    owner = await asyncpg.connect(owner_url)
    await owner.execute(OLD_CALLS)
    await owner.execute(SPENT)
    await owner.execute("VACUUM ANALYZE")
    ids = dict(await owner.fetch("SELECT workspace_id, id FROM gateway_keys"))
    await owner.close()
    apps = [(App(ids[who.workspace], who.workspace), who) for who in customers]
    settings = load_settings(gateway_settings(ours, "unused"), GatewaySettings)
    found: dict = {}
    async with open_pool(settings, "*") as pool:  # exactly the gateway's own
        ledger = Ledger(pool)
        order = list(LOADS.items())
        random.shuffle(order)
        for name, (rate, count) in order:
            found[name] = await at_rate(ledger, apps[:count], rate)
        most = await most_per_second(ledger, *apps[0])
    return {"timings_ms": found, "most_calls_per_second_on_one_key": most}


def main() -> None:
    server = os.environ["POSTGRES_SERVER"]
    began = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with new_user(server) as user, new_database(server) as url:
        if password := os.environ.get("PGPASSWORD"):  # the server in the cluster asks for one
            on_postgres(server, f"ALTER ROLE {user} PASSWORD '{password}'")
        ours = prepare(url, user)
        customers = [add_customer(url, cap=CAP) for _ in range(CUSTOMERS)]
        found = uvloop.run(measure(url, ours, customers))
        check_books(url)
    print(json.dumps({"version": sys.argv[1], "began": began, **found}))


if __name__ == "__main__":
    main()
