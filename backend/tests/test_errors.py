"""Every problem reaches the app as the exception that OpenAI's own library has for it."""

import json
from collections.abc import Iterator
from types import SimpleNamespace
from uuid import uuid4

import httpx2
import openai
import pytest
from pydantic import SecretStr

from backend.gateway import forward
from backend.gateway.app import app
from backend.gateway.ledger import App, Price, Rates
from backend.gateway.watch import NotWatching
from backend.tests.customer import PROVIDER_KEY
from backend.tests.test_first_call import DOLLAR, HELLO, World, running
from experiments.common.processes import new_database

HEADERS = {"Authorization": "Bearer fake-key", "Content-Type": "application/json"}
NO_CREDIT = "provider_credit_used_up"


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database, app_user) as found:
        yield found


def ask(world: World, answer: dict, retries: int = 0, stream: bool = False):
    """Tell the pretend provider how to refuse. Returns the error and how many calls arrived."""
    customer = world.customer()
    before = len(world.seen())
    client = world.client(customer.gateway_key).with_options(max_retries=retries)
    with pytest.raises(openai.APIStatusError) as problem:
        client.chat.completions.create(
            model="openai/says",
            messages=[{"role": "user", "content": json.dumps(answer)}],
            stream=stream,
        )
    text = problem.value.response.text + str(problem.value.response.headers)
    assert PROVIDER_KEY not in text
    assert "provider's own words" not in text
    # OpenAI does not say that a refusal is free, except that nobody owns an unknown key.
    assert (world.settled(customer) == 0) == (answer["status"] == 401)
    return problem.value, len(world.seen()) - before


@pytest.mark.parametrize(
    ("status", "error", "exception", "seen", "code"),
    [
        (400, {}, openai.BadRequestError, 400, "provider_refused"),
        (402, {}, openai.APIStatusError, 402, NO_CREDIT),
        (403, {}, openai.PermissionDeniedError, 403, "provider_refused"),
        (404, {}, openai.NotFoundError, 404, "provider_refused"),
        (422, {}, openai.UnprocessableEntityError, 422, "provider_refused"),
        # Not 401: the app would look for the mistake in its gateway key.
        (401, {}, openai.APIStatusError, 424, "provider_key_rejected"),
        # Not 429: OpenAI says that trying again does not help.
        (429, {"type": "insufficient_quota"}, openai.APIStatusError, 402, NO_CREDIT),
        (429, {"code": "credit_balance_exhausted"}, openai.APIStatusError, 402, NO_CREDIT),
        (307, {}, openai.APIStatusError, 424, "provider_failed"),
        (204, {}, openai.APIStatusError, 424, "provider_failed"),
    ],
)
@pytest.mark.parametrize("stream", [False, True])
def test_a_refusal_that_stays_is_not_tried_again(
    world, status, error, exception, seen, code, stream
):
    answer = {"status": status, "error": error}
    problem, calls = ask(world, answer, retries=1, stream=stream)
    assert type(problem) is exception
    assert (problem.status_code, problem.code) == (seen, code)
    assert calls == 1


@pytest.mark.parametrize(
    ("status", "exception"),
    [
        (429, openai.RateLimitError),
        (500, openai.InternalServerError),
        (503, openai.InternalServerError),
        (529, openai.InternalServerError),
    ],
)
def test_a_refusal_that_passes_is_tried_again(world, status, exception):
    problem, calls = ask(world, {"status": status, "headers": {"Retry-After": "0"}}, retries=1)
    assert type(problem) is exception
    assert problem.status_code == status
    assert calls == 2


def test_a_provider_can_ask_not_to_be_called_again(world):
    answer = {"status": 503, "headers": {"x-should-retry": "false"}}
    problem, calls = ask(world, answer, retries=1)
    assert problem.status_code == 503
    assert calls == 1


@pytest.mark.parametrize(
    ("value", "passed_on"),
    [
        ("7", "7"),
        ("86400", "86400"),
        (PROVIDER_KEY, None),
        ("-1", None),
        ("1234567", None),
        ("", None),
    ],
)
def test_only_a_safe_waiting_time_is_passed_on(world, value, passed_on):
    problem, _ = ask(world, {"status": 429, "headers": {"Retry-After": value}})
    assert problem.response.headers.get("retry-after") == passed_on


@pytest.mark.parametrize(
    ("param", "shown"), [("temperature", "temperature"), (PROVIDER_KEY, None), (["x"], None)]
)
def test_the_field_is_named_if_it_is_one_of_ours(world, param, shown):
    problem, _ = ask(world, {"status": 400, "error": {"param": param, "code": ["x"]}})
    assert problem.param == shown
    assert ("temperature" in problem.message) == bool(shown)


@pytest.mark.parametrize("body", ["", "[]", '{"error": "x"}', "<html>"])
def test_a_refusal_in_another_shape_is_understood_too(world, body):
    problem, _ = ask(world, {"status": 429, "body": body})
    assert problem.code == "provider_refused"


def test_a_wrong_gateway_key(world):
    with pytest.raises(openai.AuthenticationError) as problem:
        world.client("fake-wrong").chat.completions.create(model="openai/m", messages=HELLO)
    assert problem.value.code == "invalid_api_key"


@pytest.mark.parametrize("path", ["/v1/embeddings", "/", "/v1/chat/completions/", "/health/"])
def test_an_unknown_address(world, path):
    answer = httpx2.post(world.url + path, headers=HEADERS, json={})
    assert answer.status_code == 404
    assert answer.json()["error"]["code"] == "unknown_url"


def test_openais_library_understands_an_unknown_address(world):
    with pytest.raises(openai.NotFoundError) as problem:
        world.client("fake-key").embeddings.create(model="openai/m", input="x")
    assert problem.value.code == "unknown_url"


def test_a_wrong_method(world):
    answer = httpx2.get(f"{world.url}/v1/chat/completions", headers=HEADERS)
    assert answer.status_code == 405
    assert answer.headers["allow"] == "POST"
    assert answer.json()["error"]["code"] == "method_not_allowed"


async def send_inside() -> httpx2.Response:
    """Call the gateway inside this process, so that a test can break a part of it."""
    inside = httpx2.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx2.AsyncClient(transport=inside, base_url="http://gateway") as client:
        body = {"model": "openai/m", "messages": HELLO}
        return await client.post("/v1/chat/completions", headers=HEADERS, json=body)


def broken(*_: object, **__: object):
    raise RuntimeError(f"secret {PROVIDER_KEY}")


async def test_a_mistake_in_the_gateway_itself(monkeypatch):
    monkeypatch.setattr(app.state, "pool", None, raising=False)
    monkeypatch.setattr(app.state, "watcher", NotWatching(), raising=False)
    monkeypatch.setattr(forward, "find_app", broken)
    answer = await send_inside()
    assert answer.status_code == 500
    assert answer.json()["error"]["code"] == "internal_error"
    assert PROVIDER_KEY not in answer.text


async def test_a_mistake_after_the_reservation_is_charged_and_does_not_show_the_key(
    monkeypatch, caplog
):
    charged = []

    class PretendLedger:
        async def reserve(self, *_):
            return uuid4()

        async def settle(self, _, result):
            charged.append((result.status, result.cost))

    async def known(*_):
        return App(uuid4(), uuid4())

    async def route(*_):
        return uuid4(), SecretStr(PROVIDER_KEY), Price((Rates(DOLLAR, DOLLAR),))

    client = SimpleNamespace(send=broken, build_request=broken)
    parts = {"pool": None, "ledger": PretendLedger(), "client": client, "watcher": NotWatching()}
    for name, value in parts.items():
        monkeypatch.setattr(app.state, name, value, raising=False)
    monkeypatch.setattr(forward, "find_app", known)
    monkeypatch.setattr(forward, "find_route", route)
    answer = await send_inside()
    assert answer.status_code == 500
    assert answer.json()["error"]["code"] == "internal_error"
    assert charged == [(500, None)]
    assert "RuntimeError" in caplog.text
    assert PROVIDER_KEY not in answer.text + caplog.text
