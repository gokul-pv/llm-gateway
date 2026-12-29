"""The attacks of the cap experiment, now against the product.

`check` compares the cap with the provider's own bill, not with what we believe.
"""

import asyncio
import random
import signal
import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx2
import pytest

from backend.tests.customer import Customer, add_customer, budget, gateway_settings, query
from backend.tests.database import check_books, prepare
from experiments.cap.targets import MAX_OUTPUT, PROMPT, Target
from experiments.cap.test_cap import CAP, check, many, results
from experiments.common.processes import free_port, get_json, running_app, start_app, stop

GATEWAY = "backend.tests.pretend_gateway:app"
LEAVE = {"stream": True, "leave_early": True}


class Product(Target):
    customer: Customer
    ours: str  # the database for the gateway, with fewer rights

    async def call(self, client: httpx2.AsyncClient, stream=False, leave_early=False) -> int:
        body = {
            "model": "openai/m",
            "messages": [{"role": "user", "content": PROMPT}],
            "max_tokens": MAX_OUTPUT,
            "stream": stream,
        }
        headers = {"Authorization": f"Bearer {self.customer.gateway_key}"}
        async with client.stream("POST", self.url + self.path, json=body, headers=headers) as a:
            async for _ in a.aiter_bytes():
                if leave_early:
                    break
            return a.status_code


@contextmanager
def provider_for(database_url: str, user: str, **env: str) -> Iterator[Product]:
    """A pretend provider and a customer with a cap worth ten calls. No gateway yet."""
    ours = prepare(database_url, user)
    with running_app("backend.tests.pretend_provider:app", 1, **env) as provider:
        target = Product("product", "", provider, "/v1/chat/completions", database_url)
        target.customer, target.ours = add_customer(database_url, CAP), ours
        yield target


def mix(seed: int) -> list[dict]:
    pick = random.Random(seed)  # noqa: S311  a repeatable order, not a secret
    return [pick.choice([{}, {"stream": True}, LEAVE]) for _ in range(120)]


@pytest.mark.parametrize(
    ("plan", "together"),
    [
        pytest.param([{}] * 30, 1, id="one at a time"),
        pytest.param([{}] * 50, 50, id="many at once"),
        pytest.param([{"stream": True}] * 30, 1, id="streamed"),
        pytest.param([LEAVE] * 30, 1, id="caller leaves early"),
        *[pytest.param(mix(seed), 30, id=f"random mix {seed}") for seed in (1, 2, 3)],
    ],
)
def test_the_bill_never_passes_the_cap(database_url, app_user, plan, together):
    with provider_for(database_url, app_user) as target:
        settings = gateway_settings(target.ours, target.provider_url)
        # Four processes, because a lock inside one process would prove nothing.
        with running_app(GATEWAY, workers=4, **settings) as target.url:
            found = results(
                target, asyncio.run(many(target, len(plan), together, plan.__getitem__))
            )
            check(found)
            deadline = time.monotonic() + 5
            while (after := budget(database_url, target.customer))["reserved_nanos"]:
                assert time.monotonic() < deadline, "a reservation was never settled"
                time.sleep(0.05)
            assert found["bill"] <= after["spent_nanos"] <= CAP
            check_books(database_url)


def test_reservations_survive_a_killed_gateway(database_url, app_user):
    # Streams of about 10 seconds, so no call can finish before the gateway is killed.
    with provider_for(database_url, app_user, FAKE_CHUNK_GAP_MS="500") as target:
        port = free_port()
        target.url = f"http://127.0.0.1:{port}"
        settings = gateway_settings(target.ours, target.provider_url)
        first = start_app(GATEWAY, port, 1, **settings)

        async def kill_during_calls() -> list:
            async with httpx2.AsyncClient(timeout=30) as client:
                calls = [asyncio.create_task(target.call(client, stream=True)) for _ in range(5)]
                deadline = time.monotonic() + 8
                while get_json(f"{target.provider_url}/bill")["calls"] < 5:
                    assert time.monotonic() < deadline, "the calls never reached the provider"
                    await asyncio.sleep(0.02)
                stop(first, signal.SIGKILL)
                return await asyncio.gather(*calls, return_exceptions=True)

        try:
            broken = asyncio.run(kill_during_calls())
        finally:
            stop(first)
        assert all(isinstance(b, httpx2.HTTPError) for b in broken), broken
        held = budget(database_url, target.customer)["reserved_nanos"]
        assert held > 0
        check_books(database_url)

        second = start_app(GATEWAY, port, 1, **settings)
        try:
            found = results(target, asyncio.run(many(target, 30, 30, lambda i: {})))
        finally:
            stop(second)
        check(found)
        after = budget(database_url, target.customer)
        assert after["reserved_nanos"] == held, "nobody may use the money of a lost call"
        assert found["bill"] <= after["spent_nanos"] + held <= CAP
        check_books(database_url)

        # 15 minutes later, a running gateway charges the lost calls without being asked.
        query(database_url, "UPDATE calls SET created_at = created_at - interval '15 minutes'")
        settings["PRETEND_LIMITS"] = '{"LOOK_AGAIN_SECONDS": 0.1}'
        with running_app(GATEWAY, 1, **settings):
            deadline = time.monotonic() + 5
            while (end := budget(database_url, target.customer))["reserved_nanos"]:
                assert time.monotonic() < deadline, "the lost calls were never charged"
                time.sleep(0.05)
        assert end["spent_nanos"] == after["spent_nanos"] + held
        check_books(database_url)
