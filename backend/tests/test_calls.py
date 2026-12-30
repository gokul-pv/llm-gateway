"""Each call leaves one record with numbers and names, and never a text or a key."""

import json
import socketserver
import threading
import time
from collections.abc import Iterator
from urllib.parse import urlsplit

import httpx2
import pytest

from backend.gateway.calls import CALLER_LEFT
from backend.tests.customer import (
    INPUT_PRICE,
    OUTPUT_PRICE,
    PROVIDER_KEY,
    Customer,
    budget,
    gateway_settings,
    query,
)
from backend.tests.database import check_books, dump, prepare
from backend.tests.test_apps import DISCONNECT
from backend.tests.test_first_call import DOLLAR, HELLO, REAL_COST, World, post, running
from experiments.common.processes import free_port, new_database, on_postgres, running_app

PLANTED = "planted-question"
LAST = """
SELECT c.*, g.name FROM calls c JOIN gateway_keys g ON g.id = c.gateway_key_id
WHERE c.workspace_id = $1 ORDER BY c.created_at DESC LIMIT 1
"""
COUNT = "SELECT count(*) AS n FROM calls WHERE workspace_id = $1"
TOKENS = ("input_tokens", "output_tokens", "cached_tokens", "thinking_tokens")


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database, app_user) as found:
        yield found


def record(world: World, customer: Customer, count: int = 1) -> dict:
    """The last record, once it is complete. There must be exactly as many as calls."""
    deadline = time.monotonic() + 5
    while (found := query(world.database, LAST, customer.workspace))["charged_nanos"] is None:
        assert time.monotonic() < deadline, "the record was never completed"
        time.sleep(0.02)
    assert query(world.database, COUNT, customer.workspace)["n"] == count
    return found


def tokens(found: dict) -> tuple:
    return tuple(found[name] for name in TOKENS)


def says(status: int, body: object = None, **more) -> dict:
    """A request that tells the pretend provider what to answer."""
    wanted = {"status": status} | ({"body": json.dumps(body)} if body is not None else {})
    text = json.dumps(wanted)
    return {"model": "openai/says", "messages": [{"role": "user", "content": text}]} | more


def answer_with(usage: dict) -> dict:
    message = {"role": "assistant", "content": PLANTED}
    choice = {"index": 0, "message": message, "finish_reason": "stop"}
    return {"choices": [choice], "usage": usage}


@pytest.mark.parametrize("stream", [False, True])
def test_a_successful_call(world, stream):
    customer = world.customer()
    question: list = [{"role": "user", "content": PLANTED}]
    body = {"model": "openai/m", "messages": question, "stream": stream}
    began = time.monotonic()
    assert post(world, customer.gateway_key, body).status_code == 200
    took = (time.monotonic() - began) * 1000
    found = record(world, customer)
    assert (found["name"], found["provider"], found["model"]) == ("my app", "openai", "m")
    assert (found["status"], tokens(found)) == (200, (4, 1000, None, None))
    assert found["charged_nanos"] == 4 * 150 + 1000 * 750
    # The pretend provider waits 50 ms before its first piece, and 5 ms before each other one.
    assert 50 <= found["delay_ms"] <= took - (50 if stream else 0)
    # The end of a stream comes later than its beginning; any other answer comes at once.
    assert found["delay_ms"] + (50 if stream else 0) <= found["total_ms"] <= took + 1


@pytest.mark.parametrize(
    ("body", "status", "provider"),
    [
        ({"messages": [{"role": "user", "content": PLANTED}]}, 400, None),
        ({"model": "openai/m", "messages": HELLO, PLANTED: 1}, 400, None),
        ({"model": PLANTED, "messages": HELLO}, 404, None),
        ({"model": f"{PLANTED}/m", "messages": HELLO}, 404, None),
        ({"model": f"openai/{PLANTED}", "messages": HELLO}, 400, "openai"),  # no price for it
    ],
)
def test_a_refused_call(world, body, status, provider):
    customer = world.customer()
    assert post(world, customer.gateway_key, body).status_code == status
    found = record(world, customer)
    assert (found["status"], found["provider"], found["model"]) == (status, provider, None)
    assert (found["charged_nanos"], tokens(found)) == (0, (None,) * 4)
    assert found["total_ms"] == found["delay_ms"]


def test_a_call_that_does_not_fit_under_the_cap(world):
    customer = world.customer(cap=1000)
    assert post(world, customer.gateway_key).status_code == 402
    found = record(world, customer)
    assert (found["status"], found["provider"], found["model"]) == (402, "openai", "m")
    assert found["charged_nanos"] == 0


def test_a_call_without_a_valid_gateway_key_has_no_record(world):
    """We do not know whose it is, and a stranger could fill the table."""
    before = query(world.database, "SELECT count(*) AS n FROM calls")
    assert post(world, "fake-unknown").status_code == 401
    assert query(world.database, "SELECT count(*) AS n FROM calls") == before


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (says(400), 400),
        (says(500), 500),
        ({"model": "openai/redirect", "messages": HELLO}, 424),
        ({"model": "openai/error-in-200", "messages": HELLO}, 502),
        ({"model": "openai/error-in-200", "messages": HELLO, "stream": True}, 502),
        ({"model": "openai/stops-early", "messages": HELLO, "stream": True}, 502),
    ],
)
def test_a_failed_call_is_charged_in_full_and_recorded(world, body, status):
    customer = world.customer()
    post(world, customer.gateway_key, body)
    found = record(world, customer)
    assert (found["status"], tokens(found)) == (status, (None,) * 4)
    assert found["charged_nanos"] == found["amount_nanos"] > 4096 * 750


@pytest.mark.parametrize(
    ("provider", "answered", "free"),
    [
        ("openai", 401, True),  # a key that nobody knows has nobody who pays
        ("openai", 429, False),  # OpenAI does not say that it bills nothing, so we stay careful
        ("groq", 500, False),
        ("gemini", 400, True),
        ("gemini", 503, True),
        ("openrouter", 402, True),
        ("openrouter", 307, False),  # not an answer that its documents talk about
    ],
)
def test_a_refusal_that_the_provider_does_not_bill_costs_nothing(world, provider, answered, free):
    customer = world.customer(provider=provider)
    body = says(answered) | {"model": f"{provider}/says"}
    # Two of them would mislead the app, so it gets 424.
    expected = 424 if answered in (401, 307) else answered
    assert post(world, customer.gateway_key, body).status_code == expected
    found = record(world, customer)
    assert found["amount_nanos"] > 0
    assert found["charged_nanos"] == (0 if free else found["amount_nanos"])
    assert world.settled(customer) == found["charged_nanos"]


def test_a_call_that_never_reached_the_provider_costs_nothing(postgres_server, app_user):
    with new_database(postgres_server) as database:
        ours = prepare(database, app_user)
        nobody = f"http://127.0.0.1:{free_port()}"
        settings = gateway_settings(ours, nobody)
        with running_app("backend.tests.pretend_gateway:app", 1, **settings) as url:
            world = World(database, nobody, url)
            for stream in (False, True):
                customer = world.customer()
                body = {"model": "openai/m", "messages": HELLO, "stream": stream}
                assert post(world, customer.gateway_key, body).status_code == 502
                found = record(world, customer)
                assert (found["status"], found["charged_nanos"]) == (502, 0)
                assert world.settled(customer) == 0
        check_books(database)


def test_a_call_whose_connection_breaks_after_sending_is_charged_in_full(postgres_server, app_user):
    """The provider got it, so it may bill it."""
    arrived = []

    class HangUp(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            arrived.append(self.rfile.readline())

    with (
        new_database(postgres_server) as database,
        socketserver.TCPServer(("127.0.0.1", 0), HangUp) as provider,
    ):
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        ours = prepare(database, app_user)
        address = f"http://127.0.0.1:{provider.server_address[1]}"
        settings = gateway_settings(ours, address)
        with running_app("backend.tests.pretend_gateway:app", 1, **settings) as url:
            world = World(database, address, url)
            customer = world.customer()
            answer = post(world, customer.gateway_key, {"model": "openai/m", "messages": HELLO})
            found = record(world, customer)
        provider.shutdown()
    assert arrived[0].startswith(b"POST ")
    assert (answer.status_code, found["status"]) == (502, 502)
    assert found["charged_nanos"] == found["amount_nanos"] > 0


def test_a_caller_who_leaves(world):
    customer = world.customer()
    body = {"model": "openai/m", "messages": HELLO, "stream": True}
    headers = {"Authorization": f"Bearer {customer.gateway_key}"}
    url = f"{world.url}/v1/chat/completions"
    with httpx2.stream("POST", url, headers=headers, json=body) as answer:
        next(answer.iter_bytes())
    found = record(world, customer)
    assert (found["status"], found["model"], tokens(found)) == (CALLER_LEFT, "m", (None,) * 4)
    assert found["charged_nanos"] == found["amount_nanos"]


@pytest.mark.parametrize(
    ("details", "expected"),
    [
        (
            {
                "prompt_tokens_details": {"cached_tokens": 3, "audio_tokens": 0},
                "completion_tokens_details": {"reasoning_tokens": 7},
            },
            (3, 7),
        ),
        ({"prompt_tokens_details": None, "completion_tokens_details": {}}, (None, None)),
        # Strange details must not hide the two numbers that we charge for.
        (
            {
                "prompt_tokens_details": "x",
                "completion_tokens_details": {"reasoning_tokens": -1},
            },
            (None, None),
        ),
    ],
)
def test_cached_and_thinking_tokens(world, details, expected):
    customer = world.customer()
    usage = {"prompt_tokens": 10, "completion_tokens": 20} | details
    body = says(200, answer_with(usage))
    assert post(world, customer.gateway_key, body).status_code == 200
    found = record(world, customer)
    assert tokens(found) == (10, 20, *expected)
    assert found["charged_nanos"] == 10 * 150 + 20 * 750


def test_a_cost_above_the_reservation_is_charged_and_visible(world):
    customer = world.customer()
    usage = {"prompt_tokens": 2_000_000, "completion_tokens": 2_000_000}
    body = says(200, answer_with(usage), max_tokens=10)
    assert post(world, customer.gateway_key, body).status_code == 200
    found = record(world, customer)
    assert found["charged_nanos"] == 2 * (INPUT_PRICE + OUTPUT_PRICE)
    assert found["charged_nanos"] > DOLLAR > found["amount_nanos"]
    assert budget(world.database, customer)["spent_nanos"] == found["charged_nanos"]
    # The cap of one dollar is passed. This call was already paid, but there is no next one.
    assert post(world, customer.gateway_key).status_code == 402


def test_a_number_that_the_database_cannot_store_is_not_believed(world):
    customer = world.customer()
    usage = {"prompt_tokens": 1, "completion_tokens": 10**30}
    assert post(world, customer.gateway_key, says(200, answer_with(usage))).status_code == 200
    found = record(world, customer)
    assert (found["charged_nanos"], tokens(found)) == (found["amount_nanos"], (None,) * 4)


def test_a_cancelled_app_keeps_its_name_and_its_costs(world):
    customer = world.customer()
    for _ in range(2):
        assert post(world, customer.gateway_key).status_code == 200
    query(
        world.database,
        "UPDATE gateway_keys SET cancelled_at = now() WHERE workspace_id = $1",
        customer.workspace,
    )
    assert post(world, customer.gateway_key).status_code == 401
    sql = """
        SELECT g.name, sum(c.charged_nanos) AS nanos
        FROM gateway_keys g JOIN calls c ON c.gateway_key_id = g.id
        WHERE g.workspace_id = $1 GROUP BY g.id
    """
    found = query(world.database, sql, customer.workspace)
    assert found == {"name": "my app", "nanos": 2 * REAL_COST}


def free_customer(world: World) -> Customer:
    customer = world.customer()
    sql = "UPDATE provider_keys SET free = true WHERE id = $1"
    query(world.database, sql, customer.provider_key)
    return customer


@pytest.mark.parametrize("stream", [False, True])
def test_a_free_call_costs_nothing_and_is_recorded(world, stream):
    customer = free_customer(world)
    body = {"model": "openai/no-price", "messages": HELLO, "stream": stream}
    assert post(world, customer.gateway_key, body).status_code == 200
    found = record(world, customer)
    assert (found["status"], found["model"], found["charged_nanos"]) == (200, "no-price", 0)
    assert tokens(found)[:2] == (1, 1000)


@pytest.mark.parametrize("price", [True, False])
def test_a_free_call_that_fails(world, price):
    """Without a price and without an answer, the model's name could be any text."""
    customer = free_customer(world)  # this also adds the prices again
    if not price:
        query(world.database, "DELETE FROM prices WHERE model = 'bad-key'")
    body = {"model": "openai/bad-key", "messages": HELLO}
    assert post(world, customer.gateway_key, body).status_code == 424
    found = record(world, customer)
    assert (found["model"], found["charged_nanos"]) == ("bad-key" if price else None, 0)


def test_no_text_and_no_key_is_in_the_database(world):
    """After all the calls above, and with every place that could hold a text."""
    customer = world.customer()
    question: list = [{"role": "user", "content": PLANTED}]
    more = {"user": PLANTED, "stop": PLANTED, "metadata": {PLANTED: PLANTED}}
    post(world, customer.gateway_key, {"model": "openai/m", "messages": question} | more)
    post(world, customer.gateway_key, says(400, {"error": {"message": PLANTED}}))
    post(world, customer.gateway_key, {"model": f"openai/{PROVIDER_KEY}", "messages": HELLO})
    record(world, customer, count=3)
    stored = dump(world.database)
    assert "calls: " in stored
    for text in (PLANTED, PROVIDER_KEY, customer.gateway_key):
        assert text not in stored
        assert text.encode().hex() not in stored


@pytest.mark.parametrize("free", [False, True])
def test_the_database_stops_in_the_middle_of_a_call(postgres_server, free, app_user):
    """The app gets its answer, because the call is already counted: at its highest cost."""
    with new_database(postgres_server) as database, running(database, app_user) as world:
        customer = free_customer(world) if free else world.customer()
        answers: list[httpx2.Response] = []
        body = {"model": "openai/silent", "messages": HELLO}  # the answer takes 3 seconds
        caller = threading.Thread(
            target=lambda: answers.append(post(world, customer.gateway_key, body))
        )
        caller.start()
        deadline = time.monotonic() + 5
        while not world.seen():
            assert time.monotonic() < deadline, "the call never reached the provider"
            time.sleep(0.02)
        name = urlsplit(database).path[1:]
        assert name.startswith("llm_gateway_test_")
        on_postgres(postgres_server, f"ALTER DATABASE {name} ALLOW_CONNECTIONS false")
        on_postgres(postgres_server, DISCONNECT.format(name=name))
        caller.join()
        assert [answer.status_code for answer in answers] == [200]
        assert post(world, customer.gateway_key).status_code == 503

        on_postgres(postgres_server, f"ALTER DATABASE {name} ALLOW_CONNECTIONS true")
        found = query(database, LAST, customer.workspace)
        assert (found["status"], found["charged_nanos"]) == (None, None)  # still open
        after = budget(database, customer)
        assert after["reserved_nanos"] == found["amount_nanos"]
        assert (found["amount_nanos"] == 0) == free
        assert after["spent_nanos"] == 0
        check_books(database)
