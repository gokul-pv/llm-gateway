"""One call through everything: OpenAI's own library, our gateway and a pretend provider."""

import contextlib
import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx2
import openai
import pytest

from backend.tests.customer import (
    PROVIDER_KEY,
    Customer,
    add_customer,
    budget,
    gateway_settings,
    query,
)
from backend.tests.database import check_books, prepare
from backend.tests.pretend_provider import TEXT
from backend.tests.test_apps import DISCONNECT
from experiments.common.processes import get_json, new_database, on_postgres, running_app

DOLLAR = 1_000_000_000
HELLO: list = [{"role": "user", "content": "hello"}]
# 5 bytes of text are 1 token for the pretend provider, which answers with 1000 tokens.
REAL_COST = 1 * 150 + 1000 * 750
MODELS = (
    "m",
    "redirect",
    "bad-key",
    "stops-early",
    "fails-at-once",
    "says-nothing",
    "empty-start",
    "slow-start",
    "rare-text",
    "false-count",
    "error-in-200",
    "error-in-choice",
    "not-json",
    "odd-error",
    "other-shape",
    "full-message",
    "says",
    "silent",
    "pause",
    "flood",
)


@dataclass
class World:
    database: str
    provider: str
    url: str

    def customer(self, cap: int = DOLLAR, provider: str = "openai") -> Customer:
        return add_customer(self.database, cap, MODELS, provider)

    def client(self, key: str) -> openai.OpenAI:
        return openai.OpenAI(base_url=f"{self.url}/v1", api_key=key, max_retries=0)

    def seen(self) -> list:
        return get_json(f"{self.provider}/seen")  # type: ignore[return-value]

    def settled(self, customer: Customer) -> int:
        """Spending once nothing is reserved. A stream settles just after its last piece."""
        deadline = time.monotonic() + 5
        while (found := budget(self.database, customer))["reserved_nanos"]:
            assert time.monotonic() < deadline, "the reservation was never settled"
            time.sleep(0.02)
        return found["spent_nanos"]


@contextlib.contextmanager
def running(database: str, user: str, limits: dict | None = None, **more: str) -> Iterator[World]:
    ours = prepare(database, user)
    with running_app("backend.tests.pretend_provider:app") as provider:
        settings = gateway_settings(ours, provider)
        settings["PRETEND_LIMITS"] = json.dumps(limits or {})
        with running_app("backend.tests.pretend_gateway:app", 1, **settings, **more) as url:
            yield World(database, provider, url)
            check_books(database)


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database, app_user) as found:
        yield found


def test_openai_library_gets_its_answer_and_the_real_cost_is_charged(world):
    customer = world.customer()
    answer = world.client(customer.gateway_key).chat.completions.create(
        model="openai/m", messages=HELLO
    )
    assert answer.choices[0].message.content == "hello " * 50
    assert world.settled(customer) == REAL_COST


@pytest.mark.parametrize("ask", [False, True])
def test_streaming(world, ask):
    customer = world.customer()
    options: dict = {"stream_options": {"include_usage": True}} if ask else {}
    chunks = list(
        world.client(customer.gateway_key).chat.completions.create(
            model="openai/m", messages=HELLO, stream=True, **options
        )
    )
    text = "".join(c.choices[0].delta.content or "" for c in chunks if c.choices)
    assert text == "hello " * 20
    # We always ask the provider for the count. The app sees it only if it asked too:
    # a piece without choices would break apps that read choices[0].
    assert [bool(c.choices) for c in chunks].count(False) == (1 if ask else 0)
    assert world.settled(customer) == REAL_COST


def test_the_provider_gets_its_own_key_and_an_output_limit(world):
    customer = world.customer()
    world.client(customer.gateway_key).chat.completions.create(model="openai/m", messages=HELLO)
    sent = world.seen()[-1]
    assert sent["authorization"] == f"Bearer {PROVIDER_KEY}"
    assert sent["body"] == {
        "model": "m",
        "messages": HELLO,
        "max_completion_tokens": 4096,
        # Without it, OpenAI uses the project's own setting, which can cost more.
        "service_tier": "default",
    }


def test_a_rare_line_separator_does_not_split_an_event(world):
    chunks = world.client(world.customer().gateway_key).chat.completions.create(
        model="openai/rare-text", messages=HELLO, stream=True
    )
    assert [c.choices[0].delta.content for c in chunks] == [TEXT]


def post(world: World, key: str | None, body: object = None) -> httpx2.Response:
    headers = {b"Authorization": f"Bearer {key}".encode()} if key else {}
    body = body or {"model": "openai/m", "messages": HELLO}
    return httpx2.post(f"{world.url}/v1/chat/completions", headers=headers, json=body)


@pytest.mark.parametrize("key", [None, "", "fake-wrong", "é"])
def test_an_unknown_gateway_key_is_refused(world, key):
    before = len(world.seen())
    answer = post(world, key)
    assert answer.status_code == 401
    assert answer.json()["error"]["code"] == "invalid_api_key"
    assert len(world.seen()) == before


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"n": 5}, 400),  # five answers cost five times as much
        ({"messages": []}, 400),
        ({"messages": [{"role": "user", "content": [{"type": "image_url"}]}]}, 400),
        ({"max_tokens": 0}, 400),
        ({"max_tokens": -1000}, 400),
        ({"max_tokens": 10**30}, 400),
        ({"max_tokens": "1000"}, 400),
        ({"model": "openai/\x00"}, 400),
        ({"model": "m"}, 404),
        ({"model": "http://127.0.0.1/m"}, 404),
        ({"model": "openai/no-price"}, 400),
        ({"model": "anthropic/m"}, 404),  # no key stored for it
    ],
)
def test_a_request_we_cannot_price_or_place_is_never_sent(world, change, status):
    customer = world.customer()
    before = len(world.seen())
    answer = post(world, customer.gateway_key, {"model": "openai/m", "messages": HELLO} | change)
    assert answer.status_code == status, answer.text
    assert answer.json()["error"]["message"]
    assert len(world.seen()) == before
    found = budget(world.database, customer)
    assert (found["spent_nanos"], found["reserved_nanos"]) == (0, 0)


def test_a_call_that_does_not_fit_under_the_cap_is_not_sent(world):
    customer = world.customer(cap=1000)
    before = len(world.seen())
    with pytest.raises(openai.APIStatusError) as problem:
        world.client(customer.gateway_key).chat.completions.create(model="openai/m", messages=HELLO)
    assert problem.value.status_code == 402
    assert problem.value.code == "spending_cap_reached"
    assert len(world.seen()) == before


@pytest.mark.parametrize("model", ["redirect", "bad-key"])
@pytest.mark.parametrize("stream", [False, True])
def test_a_provider_that_refuses(world, model, stream):
    """A redirect is not followed, and the provider's text, with the key in it, is not shown."""
    customer = world.customer()
    before = len(world.seen())
    body = {"model": f"openai/{model}", "messages": HELLO, "stream": stream}
    answer = post(world, customer.gateway_key, body)
    assert answer.status_code == 424  # not one that OpenAI's library tries again
    assert PROVIDER_KEY not in answer.text
    assert len(world.seen()) == before + 1
    # Nobody pays for a key that the provider does not know. What a redirect means, we cannot say.
    assert (world.settled(customer) == 0) == (model == "bad-key")


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "model", ["error-in-200", "error-in-choice", "not-json", "odd-error", "other-shape"]
)
def test_an_error_inside_a_successful_answer(world, model, stream):
    """Some providers answer 200 and then report an error. Its text can contain the key."""
    customer = world.customer()
    body = {"model": f"openai/{model}", "messages": HELLO, "stream": stream}
    answer = post(world, customer.gateway_key, body)
    assert answer.status_code == (200 if stream else 502)  # not a 500 of the pretend provider
    assert "provider_failed" in answer.text
    assert PROVIDER_KEY not in answer.text
    assert "[DONE]" not in answer.text
    assert world.settled(customer) >= 4096 * 750


@pytest.mark.parametrize("model", ["fails-at-once", "says-nothing"])
def test_a_stream_that_fails_before_its_first_piece_is_a_proper_error(world, model):
    """The app has nothing yet, so it gets a status and not a stream that breaks."""
    customer = world.customer()
    body = {"model": f"openai/{model}", "messages": HELLO, "stream": True}
    answer = post(world, customer.gateway_key, body)
    assert (answer.status_code, answer.json()["error"]["code"]) == (502, "provider_failed")
    assert PROVIDER_KEY not in answer.text
    assert world.settled(customer) >= 4096 * 750


def test_a_stream_may_begin_with_an_empty_line(world):
    body = {"model": "openai/empty-start", "messages": HELLO, "stream": True}
    answer = post(world, world.customer().gateway_key, body)
    assert answer.status_code == 200
    assert '"one"' in answer.text
    assert answer.text.endswith("data: [DONE]\n\n")


def test_a_stream_that_stops_early_does_not_look_finished_and_is_charged_in_full(world):
    customer = world.customer()
    client = world.client(customer.gateway_key)
    with pytest.raises(openai.APIError):
        list(
            client.chat.completions.create(
                model="openai/stops-early", messages=HELLO, stream=True, max_tokens=1000
            )
        )
    assert world.settled(customer) >= REAL_COST


def test_a_false_token_count_does_not_lower_the_spending(world):
    customer = world.customer()
    post(world, customer.gateway_key, {"model": "openai/false-count", "messages": HELLO})
    assert world.settled(customer) >= 4096 * 750


def test_a_key_moved_to_another_customer_is_not_used(world):
    victim, thief = world.customer(), world.customer()
    before = len(world.seen())
    query(
        world.database,
        "UPDATE provider_keys SET encrypted_key = "
        "(SELECT encrypted_key FROM provider_keys WHERE id = $1) WHERE id = $2",
        victim.provider_key,
        thief.provider_key,
    )
    assert post(world, thief.gateway_key).status_code == 424
    assert len(world.seen()) == before


def test_a_removed_key_is_not_used(world):
    customer = world.customer()
    before = len(world.seen())
    sql = "UPDATE provider_keys SET encrypted_key = NULL WHERE id = $1"
    query(world.database, sql, customer.provider_key)
    answer = post(world, customer.gateway_key)
    assert (answer.status_code, answer.json()["error"]["code"]) == (404, "provider_key_missing")
    assert len(world.seen()) == before
    found = budget(world.database, customer)
    assert (found["spent_nanos"], found["reserved_nanos"]) == (0, 0)


def test_nothing_is_sent_while_the_database_is_down(postgres_server, app_user):
    with new_database(postgres_server) as database, running(database, app_user) as world:
        customer = world.customer()
        assert post(world, customer.gateway_key).status_code == 200
        name = urlsplit(database).path[1:]
        assert name.startswith("llm_gateway_test_")
        on_postgres(postgres_server, f"ALTER DATABASE {name} ALLOW_CONNECTIONS false")
        on_postgres(postgres_server, DISCONNECT.format(name=name))
        with pytest.raises(openai.InternalServerError) as problem:
            world.client(customer.gateway_key).chat.completions.create(
                model="openai/m", messages=HELLO
            )
        assert problem.value.status_code == 503
        assert len(world.seen()) == 1
        # The check of the books at the end needs the database again.
        on_postgres(postgres_server, f"ALTER DATABASE {name} ALLOW_CONNECTIONS true")
