"""Can calls push the provider's bill past the spending cap?

The same tests run against glc and against our design. The tests marked
"expected to fail" for glc are the reproduced bugs. They are strict: if glc ever
passes one, the test run fails, so an outdated claim cannot stay here.
"""

import asyncio
import json
import os
import random
import signal
import time

import httpx2
import pytest

from experiments.cap.ledger import open_ledger
from experiments.cap.targets import (
    MAX_OUTPUT,
    PROMPT,
    Target,
    database,
    gateway,
    prepare,
)
from experiments.common.processes import (
    PostgresUnavailable,
    free_port,
    get_json,
    running_app,
    start_app,
    stop,
)

ONE_CALL = len(PROMPT) // 4 * 150 + MAX_OUTPUT * 750
CAP = 10 * ONE_CALL
DATABASES = ["sqlite", "postgres"]


@pytest.fixture(scope="session", autouse=True)
def postgres_problem() -> str | None:
    """Why the Postgres tests do not run, or None. CI sets REQUIRE_POSTGRES=1.

    We only try when asked. In a restricted environment, such as a coding agent's
    sandbox, each failed start can leave a shared-memory slot behind, and macOS has
    only 32 by default.
    """
    if os.environ.get("REQUIRE_POSTGRES") != "1" and "POSTGRES_SERVER" not in os.environ:
        return "set REQUIRE_POSTGRES=1 or POSTGRES_SERVER to run the Postgres tests"
    try:
        with database("postgres"):
            return None
    except PostgresUnavailable as problem:
        pytest.exit(f"Postgres cannot start here: {problem}", returncode=1)


@pytest.fixture(autouse=True)
def skip_without_postgres(request, postgres_problem):
    if postgres_problem and "postgres" in request.node.name:
        pytest.skip(postgres_problem)


def results(target: Target, statuses: list[int]) -> dict:
    bill = get_json(f"{target.provider_url}/bill")
    found = {
        "gateway": target.name,
        "sent": len(statuses),
        "accepted": statuses.count(200),
        "refused": statuses.count(402),
        "bill_as_share_of_cap": round(bill["nanos"] / CAP, 2),
    }
    print(f"\nRESULT {found}")
    if path := os.environ.get("SAVE_RESULTS"):
        test = os.environ["PYTEST_CURRENT_TEST"].split("::")[1].split(" ")[0]
        with open(path, "a") as file:
            file.write(json.dumps({"test": test, **found}) + "\n")
    assert found["accepted"] + found["refused"] == found["sent"], "unexpected status codes"
    return {**found, "bill": bill["nanos"]}


@pytest.fixture
def provider():
    with running_app("experiments.common.fake_provider:app") as url:
        yield url


def gateways(glc_fails: str | None):
    marks = [
        pytest.mark.skipif("GLC_PATH" not in os.environ, reason="set GLC_PATH to a glc checkout")
    ]
    if glc_fails:
        marks.append(pytest.mark.xfail(strict=True, raises=OverTheCap, reason=glc_fails))
    return pytest.mark.parametrize("name", [pytest.param("glc", marks=marks), *DATABASES])


class OverTheCap(AssertionError):
    pass


def check(found: dict) -> None:
    if found["bill"] > CAP:
        raise OverTheCap(f"the provider billed {found['bill']} but the cap is {CAP}")
    # Refusing everything would also stay under the cap, and would be useless.
    assert found["bill"] >= CAP * 0.5


async def many(target: Target, count: int, together: int, choose) -> list[int]:
    gate = asyncio.Semaphore(together)
    async with httpx2.AsyncClient(timeout=60, limits=httpx2.Limits(max_connections=200)) as client:

        async def one(i: int) -> int:
            async with gate:
                return await target.call(client, **choose(i))

        return await asyncio.gather(*(one(i) for i in range(count)))


@gateways(glc_fails=None)
async def test_one_at_a_time(name, provider):
    """The easy case. glc passes, which shows that the setup is fair to it."""
    with gateway(name, provider, CAP) as target:
        check(results(target, await many(target, 30, 1, lambda i: {})))


@gateways(glc_fails="the check reads past spend and reserves nothing")
async def test_many_at_once(name, provider):
    with gateway(name, provider, CAP) as target:
        check(results(target, await many(target, 50, 50, lambda i: {})))


@gateways(glc_fails="streamed calls are recorded as free")
async def test_streamed_one_at_a_time(name, provider):
    with gateway(name, provider, CAP) as target:
        check(results(target, await many(target, 30, 1, lambda i: {"stream": True})))


@gateways(glc_fails="streamed calls that the caller leaves are recorded as free")
async def test_caller_leaves_early(name, provider):
    with gateway(name, provider, CAP) as target:
        leave = {"stream": True, "leave_early": True}
        check(results(target, await many(target, 30, 1, lambda i: leave)))


@pytest.mark.parametrize("kind", DATABASES)
@pytest.mark.parametrize("seed", [1, 2, 3])
async def test_random_mix_and_ledger_matches(kind, seed, provider):
    """A random mix, and the ledger must never show less than the real bill."""
    pick = random.Random(seed)
    plan = [
        {"stream": (stream := pick.random() < 0.6), "leave_early": stream and pick.random() < 0.4}
        for _ in range(120)
    ]
    with gateway(kind, provider, CAP) as target:
        found = results(target, await many(target, 120, 30, lambda i: plan[i]))
        check(found)
        deadline = time.monotonic() + 10
        while (budget := await read_budget(target.database_url))["reserved_nanos"]:
            assert time.monotonic() < deadline, "a reservation was never settled"
            await asyncio.sleep(0.05)
        assert found["bill"] <= budget["spent_nanos"] <= CAP


@pytest.mark.parametrize("kind", DATABASES)
async def test_gateway_is_killed_mid_call(kind):
    """Kill the gateway while calls are open, restart it and keep sending.

    Each stream lasts about 10 seconds. With short ones, a slow computer could finish the
    calls before the gateway was killed, and the test failed without a mistake in the code.
    """
    slow = running_app("experiments.common.fake_provider:app", 1, FAKE_CHUNK_GAP_MS="500")
    with slow as provider, database(kind) as database_url:
        await prepare(database_url, CAP)
        port = free_port()
        env = {"PROVIDER_URL": provider, "DATABASE_URL": database_url}
        target = Target(
            kind, f"http://127.0.0.1:{port}", provider, "/v1/chat/completions", database_url
        )
        first = start_app("experiments.cap.gateway:app", port, 1, **env)
        async with httpx2.AsyncClient(timeout=30) as client:
            calls = [asyncio.create_task(target.call(client, stream=True)) for _ in range(5)]
            deadline = time.monotonic() + 8
            while get_json(f"{provider}/bill")["calls"] < 5:
                assert time.monotonic() < deadline, "the calls never reached the provider"
                await asyncio.sleep(0.02)
            stop(first, signal.SIGKILL)
            broken = await asyncio.gather(*calls, return_exceptions=True)
        assert all(isinstance(b, httpx2.HTTPError) for b in broken), broken
        before = await read_budget(database_url)
        assert before["reserved_nanos"] > 0, "the open reservations must survive the crash"

        second = start_app("experiments.cap.gateway:app", port, 1, **env)
        try:
            check(results(target, await many(target, 30, 30, lambda i: {})))
        finally:
            stop(second)

        async with open_ledger(database_url) as ledger:
            await ledger.expire(older_than_seconds=0)
        after = await read_budget(database_url)
        bill = get_json(f"{provider}/bill")["nanos"]
        assert after["reserved_nanos"] == 0
        assert bill <= after["spent_nanos"] <= CAP


@pytest.mark.parametrize("kind", DATABASES)
async def test_settling_twice_charges_once(kind):
    with database(kind) as database_url:
        await prepare(database_url, 100)
        async with open_ledger(database_url) as ledger:
            assert await ledger.reserve("test-key", "r1", 60)
            assert not await ledger.reserve("test-key", "r2", 60)
            await ledger.settle("r1", 10)
            await ledger.settle("r1", 10)
        budget = await read_budget(database_url)
        assert (budget["spent_nanos"], budget["reserved_nanos"]) == (10, 0)


async def read_budget(database_url: str) -> dict:
    async with open_ledger(database_url) as ledger:
        return await ledger.budget("test-key")
