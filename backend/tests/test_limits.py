"""Size and time of a request. One caller must not keep the gateway busy for the others."""

import json
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlsplit

import httpx2
import openai
import pytest

from backend.gateway import limits
from backend.gateway.errors import Refusal
from backend.gateway.watch import cause_of
from backend.tests.customer import OUTPUT_PRICE, budget, query
from backend.tests.test_first_call import HELLO, World, post, running
from experiments.common.processes import new_database

# The real limits take minutes, so the gateway of these tests has shorter ones.
SHORT = {"BODY_SECONDS": 1.5, "PROVIDER_SILENCE_SECONDS": 1, "CALLER_SECONDS": 1} | {
    "KEEP_ALIVE_SECONDS": 0.2
}


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database, app_user, SHORT) as found:
        yield found


def request_of(size: int) -> bytes:
    body = {"model": "openai/m", "messages": [{"role": "user", "content": ""}], "max_tokens": 10}
    empty = len(json.dumps(body))
    body["messages"] = [{"role": "user", "content": "x" * (size - empty)}]
    return json.dumps(body).encode()


@pytest.mark.parametrize("pieces", [False, True])  # in pieces, no Content-Length says the size
@pytest.mark.parametrize(("extra", "status"), [(0, 200), (1, 413)])
def test_the_size_of_a_request(world, pieces, extra, status):
    customer = world.customer()
    body = request_of(limits.MAX_BODY_BYTES + extra)
    headers = {
        "Authorization": f"Bearer {customer.gateway_key}",
        "Content-Type": "application/json",
    }
    before = len(world.seen())
    answer = httpx2.post(
        f"{world.url}/v1/chat/completions",
        headers=headers,
        content=(body[i : i + 50_000] for i in range(0, len(body), 50_000)) if pieces else body,
    )
    assert answer.status_code == status, answer.text
    assert len(world.seen()) - before == (1 if status == 200 else 0)
    if status == 413:
        assert answer.json()["error"]["code"] == "request_too_large"
        assert budget(world.database, customer)["spent_nanos"] == 0


def test_openais_library_does_not_send_a_large_request_again(world):
    client = world.client(world.customer().gateway_key).with_options(max_retries=2)
    text = "x" * (limits.MAX_BODY_BYTES * 2)
    with pytest.raises(openai.APIStatusError) as problem:
        client.chat.completions.create(
            model="openai/m", messages=[{"role": "user", "content": text}]
        )
    assert problem.value.status_code == 413
    assert problem.value.response.request.headers["x-stainless-retry-count"] == "0"


@contextmanager
def connection(world: World, key: str, headers: str) -> Iterator[socket.socket]:
    """A caller that decides itself how fast it writes and reads."""
    place = urlsplit(world.url)
    with socket.socket() as caller:
        caller.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        caller.settimeout(10)
        caller.connect((place.hostname, place.port))
        start = f"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {key}\r\n"
        caller.sendall(f"{start}Content-Type: application/json\r\n{headers}\r\n\r\n".encode())
        yield caller


def read_all(caller: socket.socket) -> bytes:
    """Until the gateway closes the connection."""
    parts = []
    while part := caller.recv(65536):
        parts.append(part)
    return b"".join(parts)


def test_an_endless_request_is_answered_before_it_ends(world):
    key = world.customer().gateway_key
    with connection(world, key, "Transfer-Encoding: chunked") as caller:
        piece = b"10000\r\n" + b"x" * 0x10000 + b"\r\n"
        for _ in range(limits.MAX_BODY_BYTES // 0x10000 + 1):
            caller.sendall(piece)
        assert caller.recv(1000).startswith(b"HTTP/1.1 413")


@pytest.mark.parametrize(("wait", "status"), [(0.5, b"200"), (2.5, b"408")])
def test_the_time_to_send_a_request(world, wait, status):
    body = json.dumps({"model": "openai/m", "messages": HELLO}).encode()
    headers = f"Content-Length: {len(body)}\r\nConnection: close"
    with connection(world, world.customer().gateway_key, headers) as caller:
        caller.sendall(body[:10])
        if status == b"408":
            answer = read_all(caller)  # it does not wait for the rest
            assert b"request_too_slow" in answer
        else:
            time.sleep(wait)
            caller.sendall(body[10:])
            answer = read_all(caller)
        assert answer.startswith(b"HTTP/1.1 " + status)


def test_a_slow_request_loses_its_connection(world):
    """Otherwise a caller could keep thousands of them open."""
    with connection(world, world.customer().gateway_key, "Content-Length: 100") as caller:
        caller.sendall(b"{")
        assert read_all(caller).startswith(b"HTTP/1.1 408")


def test_a_caller_who_leaves_in_the_middle_of_a_request(world):
    before = len(world.seen())
    with connection(world, world.customer().gateway_key, "Content-Length: 100") as caller:
        caller.sendall(b"{")
    assert post(world, world.customer().gateway_key).status_code == 200
    assert len(world.seen()) == before + 1


def test_a_provider_that_does_not_answer(world):
    customer = world.customer()
    answer = post(world, customer.gateway_key, {"model": "openai/silent", "messages": HELLO})
    assert answer.status_code == 504
    assert answer.json()["error"]["code"] == "provider_timeout"
    assert world.settled(customer) >= 4096 * OUTPUT_PRICE // 1_000_000


def test_a_provider_that_falls_silent_in_a_stream(world):
    customer = world.customer()
    body = {"model": "openai/silent", "messages": HELLO, "stream": True}
    answer = post(world, customer.gateway_key, body)
    assert "half" in answer.text
    assert "provider_failed" in answer.text
    assert "[DONE]" not in answer.text
    assert world.settled(customer) >= 4096 * OUTPUT_PRICE // 1_000_000


def test_a_silent_stream_is_kept_alive(world):
    """The pretend provider pauses once, for three times as long as we stay silent."""
    customer = world.customer()
    body = {"model": "openai/pause", "messages": HELLO, "stream": True}
    raw = post(world, customer.gateway_key, body).text
    before, after = raw.split('"one"')[1].split('"two"')
    assert 1 <= before.count("\n\n: waiting\n\n") <= 3
    assert ": waiting" not in after  # no silence there, and nothing may follow the end
    assert raw.endswith("data: [DONE]\n\n")

    # OpenAI's library ignores the lines.
    pieces = world.client(customer.gateway_key).chat.completions.create(
        model="openai/pause", messages=HELLO, stream=True
    )
    assert [piece.choices[0].delta.content for piece in pieces] == ["one", "two"]


def test_a_stream_that_starts_late_begins_with_the_line_that_keeps_it_open(world):
    customer = world.customer()
    body = {"model": "openai/slow-start", "messages": HELLO, "stream": True}
    raw = post(world, customer.gateway_key, body).text
    assert raw.startswith(": waiting\n\n")
    assert '"one"' in raw
    assert raw.endswith("data: [DONE]\n\n")


def test_a_caller_who_stops_reading_does_not_hold_the_call_open(world):
    customer = world.customer()
    body = json.dumps({"model": "openai/flood", "messages": HELLO, "stream": True}).encode()
    headers = f"Content-Length: {len(body)}"
    with connection(world, customer.gateway_key, headers) as caller:
        caller.sendall(body)
        assert caller.recv(100).startswith(b"HTTP/1.1 200")
        # The caller stays connected, but takes nothing more.
        assert world.settled(customer) >= 4096 * OUTPUT_PRICE // 1_000_000


def test_one_customer_cannot_take_all_connections(postgres_server, app_user):
    """A call counts until the last piece of its answer, and also when the app leaves."""
    two = {"OPEN_CALLS": 2}
    with new_database(postgres_server) as database, running(database, app_user, two) as world:
        customer, other = world.customer(), world.customer()
        address = f"{world.url}/v1/chat/completions"
        headers = {"Authorization": f"Bearer {customer.gateway_key}"}
        endless = {"model": "openai/silent", "messages": HELLO, "stream": True}
        short = {"model": "openai/m", "messages": HELLO}
        with httpx2.Client() as app:
            with app.stream("POST", address, headers=headers, json=endless) as first:
                parts = [first.iter_bytes()]  # kept, because a dropped one closes the stream
                next(parts[0])
                assert post(world, customer.gateway_key, short).status_code == 200
                with app.stream("POST", address, headers=headers, json=endless) as second:
                    parts.append(second.iter_bytes())
                    next(parts[1])
                    refused = post(world, customer.gateway_key, short)
                    assert refused.status_code == 429
                    assert refused.json()["error"]["code"] == "too_many_open_calls"
                    assert post(world, other.gateway_key, short).status_code == 200
        deadline = time.monotonic() + 5
        while post(world, customer.gateway_key, short).status_code != 200:
            assert time.monotonic() < deadline, "the ended calls still count"


@pytest.mark.parametrize("stream", [False, True])
def test_no_free_connection_to_a_provider(postgres_server, app_user, stream):
    """Nothing was sent, so it costs nothing, and the app hears soon that it may try again."""
    small = {"PROVIDER_CONNECTIONS": 1, "POOL_SECONDS": 0.3}
    with new_database(postgres_server) as database, running(database, app_user, small) as world:
        first, second = world.customer(), world.customer()
        # It would need the same connections, so the gateway must not even try it.
        query(
            database,
            "INSERT INTO fallbacks (workspace_id, model, backup) VALUES ($1, 'openai/m', 'groq/m')",
            second.workspace,
        )
        # It stays open until this test closes it, because nobody takes the rest of the answer.
        endless = {"model": "openai/flood", "messages": HELLO, "stream": True}
        short = {"model": "openai/m", "messages": HELLO, "stream": stream}
        address, headers = (
            f"{world.url}/v1/chat/completions",
            {"Authorization": f"Bearer {first.gateway_key}"},
        )
        with httpx2.stream("POST", address, headers=headers, json=endless) as holds_it:
            parts = holds_it.iter_bytes()
            next(parts)
            refused = post(world, second.gateway_key, short)
            assert refused.status_code == 503, refused.text
            problem = refused.json()["error"]
            assert problem["code"] == "gateway_busy"
            assert "backup" not in problem["message"]
            assert len(world.seen()) == 1  # only the call that holds the connection
            money = budget(database, second)
            assert (money["reserved_nanos"], money["spent_nanos"]) == (0, 0)
            record = "SELECT status, charged_nanos FROM calls WHERE workspace_id = $1"
            assert query(database, record, second.workspace) == {"status": 503, "charged_nanos": 0}
        world.settled(first)
        assert post(world, second.gateway_key, short).status_code == 200


def test_a_busy_gateway_counts_as_our_failure():
    """Otherwise neither the alert nor the check of a new version would see it."""
    assert cause_of(Refusal(503, "gateway_busy", "")) == "gateway"
