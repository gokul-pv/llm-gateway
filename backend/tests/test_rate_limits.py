"""What a provider says about its own limits is kept with the call."""

import json
from collections.abc import Iterator

import pytest

from backend.gateway.calls import read_limits
from backend.gateway.ledger import NOT_SAID, Limits
from backend.tests.customer import query
from backend.tests.test_first_call import World, post, running
from experiments.common.processes import new_database

LIMITS = "SELECT requests_left, requests_limit, tokens_left, tokens_limit FROM calls "
LIMITS += "WHERE workspace_id = $1"


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database, app_user) as found:
        yield found


# The names and values are from the page of Groq about rate limits (checked 2026-12-29).
GROQ = {
    "x-ratelimit-limit-requests": "14400",
    "x-ratelimit-limit-tokens": "18000",
    "x-ratelimit-remaining-requests": "14370",
    "x-ratelimit-remaining-tokens": "17997",
    "x-ratelimit-reset-requests": "2m59.56s",
}


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        (GROQ, Limits(14370, 14400, 17997, 18000)),
        ({}, NOT_SAID),
        ({"x-ratelimit-limit-tokens": "18000"}, Limits(tokens_limit=18000)),
        ({"x-ratelimit-limit-tokens": "many"}, NOT_SAID),
        ({"x-ratelimit-limit-tokens": "-1"}, NOT_SAID),
        ({"x-ratelimit-limit-tokens": "9" * 40}, NOT_SAID),
        ({"x-ratelimit-limit-tokens": "٣"}, NOT_SAID),
    ],
)
def test_reading_the_limits(headers, expected):
    assert read_limits(headers) == expected


@pytest.mark.parametrize("status", [200, 429])
def test_the_limits_are_kept_with_the_call(world, status):
    customer = world.customer(provider="groq")
    text = json.dumps({"status": status, "body": '{"choices": []}', "headers": GROQ})
    body = {"model": "groq/says", "messages": [{"role": "user", "content": text}]}
    assert post(world, customer.gateway_key, body).status_code == status
    world.settled(customer)
    assert tuple(query(world.database, LIMITS, customer.workspace).values()) == (
        14370,
        14400,
        17997,
        18000,
    )
