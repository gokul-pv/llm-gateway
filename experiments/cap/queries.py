"""How long does each database query of a paid call take in the product?

    POSTGRES_SERVER="postgresql:///postgres?host=/tmp" uv run python -m experiments.cap.queries

Takes about 20 seconds. It makes a new database on that server and removes it afterwards. 50
customers make 100 calls per second, with 100,000 old calls and all known prices in the tables.
"""

import asyncio
import os
import time
from collections import defaultdict
from collections.abc import Awaitable

import asyncpg

from backend.gateway.forward import FIND_APP, FIND_ROUTE
from backend.gateway.ledger import RESERVE, SETTLE
from backend.migrations.prices import load_prices
from backend.shared.keys import hash_gateway_key
from backend.tests.customer import Customer, add_customer
from backend.tests.database import naming, new_user, prepare
from experiments.common.processes import new_database

CUSTOMERS, CALLS, WARM_UP = 50, 1500, 100
MODEL = ("openai", "gpt-6.2-sol")
OLD_CALLS = """
INSERT INTO calls (provider_key_id, workspace_id, amount_nanos, charged_nanos, status, month)
SELECT id, workspace_id, 1, 1, 200, this_month() FROM provider_keys, generate_series(1, 2000)
"""


async def measure(url: str, ours: str, customers: list[Customer]) -> dict[str, list[float]]:
    await load_prices(url)
    times: dict[str, list[float]] = defaultdict(list)

    async def timed[T](name: str, query: Awaitable[T]) -> T:
        begin = time.perf_counter()
        found = await query
        times[name].append((time.perf_counter() - begin) * 1000)
        return found

    owner = await asyncpg.connect(url)
    await owner.execute(OLD_CALLS)
    await owner.execute("ANALYZE")
    await owner.close()

    async with asyncpg.create_pool(ours, min_size=10, max_size=10) as pool:

        async def call(who: Customer) -> None:
            key = hash_gateway_key(who.gateway_key)
            app = await timed("find the app", pool.fetchrow(FIND_APP, key))
            await timed("find key and price", pool.fetch(FIND_ROUTE, who.workspace, *MODEL))
            values = (who.provider_key, 1000, app["id"], *MODEL, None, who.workspace)
            reserve = pool.fetchval(RESERVE, *values)
            number = await timed("reserve", reserve)
            await timed("comparison: an empty query", pool.fetchval("SELECT 1"))
            nothing = [None] * 9
            await timed("settle", pool.execute(SETTLE, number, 400, 200, 1, MODEL[1], *nothing))

        begin = time.perf_counter()
        async with asyncio.TaskGroup() as group:
            for number in range(CALLS):
                await asyncio.sleep(max(0, begin + number / 100 - time.perf_counter()))
                group.create_task(call(customers[number % CUSTOMERS]))
    return times


def main() -> None:
    server = os.environ["POSTGRES_SERVER"]
    with new_user(server) as user, new_database(server) as url:
        # The gateway's own user, because Postgres checks the rules for rows only for that one.
        ours = naming(prepare(url, user), "*")
        customers = [add_customer(url, cap=10**12) for _ in range(CUSTOMERS)]
        times = asyncio.run(measure(url, ours, customers))
    print(f"{'milliseconds':28}{'p50':>6}{'p99':>6}")
    for name, all_times in times.items():
        found = sorted(all_times[WARM_UP:])
        print(f"{name:28}{found[len(found) // 2]:6.2f}{found[int(len(found) * 0.99)]:6.2f}")


if __name__ == "__main__":
    main()
