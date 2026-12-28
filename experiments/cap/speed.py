"""How long do reserving and settling take in Postgres?

    uv run python -m experiments.cap.speed

Takes about a minute and starts its own Postgres. To use a running server instead, set
POSTGRES_SERVER; a new database is made there and removed afterwards.

Calls start on a fixed schedule, whether or not earlier ones have finished, so waiting
for a connection or for the budget row is included. Two comparisons help to explain the
result: a call that only reads, and the same reservation without waiting for the disk.
Never use the second one in the product: a crash could forget a reservation.
"""

import asyncio
import json
import random
import statistics
import time
from collections import defaultdict
from pathlib import Path

import asyncpg

from experiments.cap.ledger import SCHEMA, PostgresLedger
from experiments.cap.targets import database

ROUNDS = 3
SECONDS = 3
OLD_CALLS = 100_000  # the table is not empty in real life
KEYS = 100
SCENARIOS = {
    "100 calls/s, 100 keys": (100, KEYS, "normal"),
    "100 calls/s, one key": (100, 1, "normal"),
    "200 calls/s, one key": (200, 1, "normal"),
    "400 calls/s, one key": (400, 1, "normal"),
    "comparison: only read, 100 calls/s": (100, 1, "read"),
    "comparison: no wait for disk, 100 calls/s": (100, 1, "no wait"),
}


def percentile(values: list[float], share: float) -> float:
    return sorted(values)[min(len(values) - 1, int(len(values) * share))]


async def one_call(ledger, key: str, name: str, times: dict) -> None:
    clock = time.perf_counter
    begin = clock()
    assert await ledger.reserve(key, name, 1000)
    times["reserve"].append((clock() - begin) * 1000)
    await asyncio.sleep(random.uniform(0.05, 0.25))  # the provider answers
    begin = clock()
    await ledger.settle(name, 400)
    times["settle"].append((clock() - begin) * 1000)


async def only_read(pool, times: dict) -> None:
    begin = time.perf_counter()
    await pool.fetchval("SELECT 1")
    times["read"].append((time.perf_counter() - begin) * 1000)


async def at_rate(pool, rate: int, keys: int, kind: str, name: str, times: dict) -> None:
    ledger = PostgresLedger(pool)
    begin = time.perf_counter()
    async with asyncio.TaskGroup() as group:
        for i in range(rate * SECONDS):
            await asyncio.sleep(max(0, begin + i / rate - time.perf_counter()))
            if kind == "read":
                group.create_task(only_read(pool, times))
            else:
                group.create_task(one_call(ledger, f"key-{i % keys}", f"{name}-{i}", times))


async def most_per_second(ledger) -> float:
    """20 callers use one key as fast as they can: reserve, then settle at once."""
    done = 0
    end = time.perf_counter() + SECONDS

    async def caller(n: int) -> None:
        nonlocal done
        i = 0
        while time.perf_counter() < end:
            await ledger.reserve("key-0", f"max-{n}-{i}", 1000)
            await ledger.settle(f"max-{n}-{i}", 400)
            i, done = i + 1, done + 1

    await asyncio.gather(*(caller(n) for n in range(20)))
    return done / SECONDS


async def measure(url: str) -> dict:
    times: dict = defaultdict(lambda: defaultdict(list))
    rounds: dict = defaultdict(list)
    no_wait = {"synchronous_commit": "off"}
    async with (
        asyncpg.create_pool(url, min_size=10, max_size=10) as pool,
        asyncpg.create_pool(url, min_size=10, max_size=10, server_settings=no_wait) as fast,
    ):
        ledger = PostgresLedger(pool)
        await pool.execute(SCHEMA)
        await pool.execute(
            "INSERT INTO budgets SELECT 'key-' || n, 1000000000000 FROM generate_series(0, $1) n",
            KEYS - 1,
        )
        await pool.execute(
            "INSERT INTO reservations SELECT 'old-' || n, 'key-' || n % $2, 1000, 400, 'settled'"
            " FROM generate_series(1, $1::int) n",
            OLD_CALLS,
            KEYS,
        )
        await pool.execute("ANALYZE")
        for n in range(ROUNDS):
            order = list(SCENARIOS.items())
            random.shuffle(order)
            for name, (rate, keys, kind) in order:
                found: dict = defaultdict(list)
                chosen = fast if kind == "no wait" else pool
                await at_rate(chosen, rate, keys, kind, f"{n}-{rate}-{keys}-{kind}", found)
                rounds[name].append(round(percentile(next(iter(found.values())), 0.99), 2))
                for step, values in found.items():
                    times[name][step] += values
        limit = await most_per_second(ledger)
        wrong = await pool.fetchval(
            "SELECT count(*) FROM budgets b WHERE reserved_nanos <> 0 OR spent_nanos + 400 *"
            " (SELECT count(*) FROM reservations r WHERE r.key_id = b.key_id"
            "  AND request_id LIKE 'old-%')"
            " <> (SELECT sum(charged_nanos) FROM reservations r WHERE r.key_id = b.key_id)"
        )
        assert wrong == 0, f"{wrong} budgets do not match their calls"
        settings = {
            name: await pool.fetchval("SELECT current_setting($1)", name)
            for name in ("server_version", "fsync", "synchronous_commit", "wal_sync_method")
        }
    summary = {
        name: {
            step: {
                "calls": len(values),
                "p50_ms": round(statistics.median(values), 2),
                "p99_ms": round(percentile(values, 0.99), 2),
            }
            for step, values in steps.items()
        }
        for name, steps in times.items()
    }
    return {
        "settings": settings,
        "summary": summary,
        "first_step_p99_ms_per_round": rounds,
        "most_calls_per_second_on_one_key": round(limit),
    }


def main() -> None:
    with database("postgres") as url:
        found = asyncio.run(measure(url))
    text = json.dumps(found, indent=2)
    Path(__file__).with_name("speed.json").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
