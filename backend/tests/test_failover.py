"""The five rules of docs/decisions/0011-failover.md, and the list where a user chooses backups."""

import json
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlsplit

import asyncpg
import httpx2
import openai
import pytest

from backend.tests.customer import OUTPUT_PRICE, add_customer, gateway_settings, query
from backend.tests.database import check_books
from backend.tests.test_first_call import DOLLAR, HELLO, MODELS, REAL_COST
from backend.tests.test_gateway_keys import create
from backend.tests.test_login import Browser, running_control
from backend.tests.test_provider_keys import Both, add, somebody_new
from experiments.common.processes import free_port, new_database, running_app

FIRST, SECOND = "openai/m", "groq/m"
MOST = 4096 * OUTPUT_PRICE // 1_000_000  # without the input
TRIES = """
SELECT id, backup_of, provider, status, charged_nanos, amount_nanos FROM calls
WHERE workspace_id = $1 ORDER BY created_at
"""


@contextmanager
def every_provider(postgres_server: str, app_user: str) -> Iterator[Both]:
    """W&B Inference is down: nothing listens at its address."""
    with (
        running_app("backend.tests.pretend_github:app") as github,
        new_database(postgres_server) as database,
        running_control(database, app_user, github) as control,
        running_app("backend.tests.pretend_provider:app") as provider,
    ):
        settings = gateway_settings(control.ours, provider)
        settings["PRETEND_LIMITS"] = json.dumps({"PROVIDER_SILENCE_SECONDS": 1})
        settings["PRETEND_DOWN"] = json.dumps({"wandb": f"http://127.0.0.1:{free_port()}"})
        with running_app("backend.tests.pretend_gateway:app", 1, **settings) as gateway:
            for name in ("openai", "groq", "wandb", "nvidia"):  # only for the prices
                add_customer(database, 1, MODELS, name)
            yield Both(database, control.ours, github, control.url, gateway, provider)
            check_books(database)


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[Both]:
    with every_provider(postgres_server, app_user) as found:
        yield found


class User:
    """With a paid key for each provider, and one app."""

    def __init__(
        self, world: Both, caps: dict[str, int] | None = None, browser: Browser | None = None
    ):
        self.world = world
        self.browser = browser or somebody_new(world)
        self.workspace = self.browser.me().json()["workspace"]
        self.app = create(self.browser)["key"]
        for provider in ("openai", "groq", "wandb", "nvidia"):
            cap = (caps or {}).get(provider, DOLLAR)
            add(self.browser, provider=provider, key=f"fake-key-of-{provider}", cap_nanos=cap)

    def choose(self, model: str, backup: str) -> str:
        answer = self.browser.post("/fallbacks", json={"model": model, "backup": backup})
        assert answer.status_code == 201, answer.text
        return answer.json()["id"]

    def call(self, model: str = FIRST, messages: list = HELLO, **more) -> httpx2.Response:
        return httpx2.post(
            f"{self.world.gateway}/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.app}"},
            json={"model": model, "messages": messages} | more,
        )

    def tries(self) -> list[asyncpg.Record]:
        """All calls of this user, once each has its cost."""
        deadline = time.monotonic() + 5
        while True:
            found = self.world.fetch(TRIES, self.workspace)
            if all(row["charged_nanos"] is not None for row in found):
                return found
            assert time.monotonic() < deadline, "a call was never settled"
            time.sleep(0.02)

    def spent(self) -> dict[str, int]:
        return {k["provider"]: k["spent_nanos"] for k in self.browser.get("/provider-keys").json()}


def wants(status: int, **more) -> list:
    """The pretend provider's model "says" answers with this."""
    return [{"role": "user", "content": json.dumps({"status": status} | more)}]


def who(answer: httpx2.Response) -> str | None:
    return answer.headers.get("x-gateway-model")


# Rule 1: only before the first piece of the answer.


@pytest.mark.parametrize("stream", [False, True])
def test_openais_library_gets_the_answer_of_the_backup(world, stream):
    user = User(world)
    user.choose("openai/says", SECOND)
    client = openai.OpenAI(base_url=f"{world.gateway}/v1", api_key=user.app, max_retries=0)
    raw = client.chat.completions.with_raw_response.create(
        model="openai/says", messages=wants(503), stream=stream
    )
    assert raw.headers["x-gateway-model"] == SECOND
    answer = raw.parse()
    if stream:
        text = "".join(c.choices[0].delta.content or "" for c in answer if c.choices)
    else:
        text = answer.choices[0].message.content
    assert text and set(text.split()) == {"hello"}
    assert [(t["provider"], t["status"]) for t in user.tries()] == [("openai", 503), ("groq", 200)]


@pytest.mark.parametrize("model", ["fails-at-once", "says-nothing"])
def test_a_stream_that_fails_before_its_first_piece(world, model):
    user = User(world)
    user.choose(f"openai/{model}", SECOND)
    answer = user.call(f"openai/{model}", stream=True)
    assert (answer.status_code, who(answer)) == (200, SECOND)
    assert answer.text.endswith("data: [DONE]\n\n")


@pytest.mark.parametrize("model", ["error-in-200", "stops-early", "silent"])
def test_a_stream_that_fails_later_is_not_sent_again(world, model):
    user = User(world)
    user.choose(f"openai/{model}", SECOND)
    answer = user.call(f"openai/{model}", stream=True)
    assert who(answer) == f"openai/{model}"
    assert "provider_failed" in answer.text
    assert "[DONE]" not in answer.text
    assert [t["provider"] for t in user.tries()] == ["openai"]


# Rule 2: only for problems at the provider.


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("model", "messages"),
    [
        ("openai/says", wants(429)),
        ("openai/says", wants(500)),
        ("openai/says", wants(529)),
        ("wandb/m", HELLO),  # no connection
    ],
)
def test_a_problem_at_the_provider(world, model, messages, stream):
    user = User(world)
    user.choose(model, SECOND)
    answer = user.call(model, messages, stream=stream)
    assert (answer.status_code, who(answer)) == (200, SECOND)
    assert len(user.tries()) == 2


@pytest.mark.parametrize("model", ["silent", "error-in-200", "error-in-choice"])
def test_a_provider_that_is_silent_or_reports_an_error_in_its_answer(world, model):
    user = User(world)
    user.choose(f"openai/{model}", SECOND)
    answer = user.call(f"openai/{model}")
    assert (answer.status_code, who(answer)) == (200, SECOND)


@pytest.mark.parametrize(
    ("messages", "status"),
    [
        (wants(400), 400),
        (wants(401), 424),
        (wants(402), 402),
        (wants(403), 403),
        (wants(404), 404),
        (wants(408), 408),
        (wants(451), 451),
        (wants(429, error={"code": "insufficient_quota"}), 402),  # as a full cap, but over there
        (wants(307), 424),
    ],
)
def test_any_other_problem_goes_back_to_the_app(world, messages, status):
    user = User(world)
    user.choose("openai/says", SECOND)
    answer = user.call("openai/says", messages)
    assert (answer.status_code, who(answer)) == (status, None)
    assert [t["provider"] for t in user.tries()] == ["openai"]


def test_a_full_cap_and_a_wrong_request_do_not_switch(world):
    user = User(world, {"openai": 1})
    user.choose(FIRST, SECOND)
    assert user.call().status_code == 402
    assert user.call(n=2).status_code == 400
    assert user.spent() == dict.fromkeys(("groq", "nvidia", "openai", "wandb"), 0)


# Rule 3: each try has its own reservation under its own cap.


def test_both_providers_are_paid_under_their_own_caps(world):
    user = User(world)
    user.choose("openai/says", SECOND)
    assert user.call("openai/says", wants(500)).status_code == 200
    first, second = user.tries()
    # OpenAI does not say that a refusal is free. The words "status 500" are 3 tokens here.
    assert first["charged_nanos"] == first["amount_nanos"] >= MOST
    assert REAL_COST <= second["charged_nanos"] < REAL_COST + 10_000 < MOST
    assert user.spent() == {"nvidia": 0, "wandb": 0} | {
        "openai": first["charged_nanos"],
        "groq": second["charged_nanos"],
    }


def test_a_first_try_that_was_never_sent_costs_nothing(world):
    user = User(world)
    user.choose("wandb/m", SECOND)
    assert user.call("wandb/m").status_code == 200
    assert (user.spent()["wandb"], user.spent()["groq"]) == (0, REAL_COST)


@pytest.mark.parametrize(
    ("caps", "backup", "more", "why"),
    [
        ({"groq": 1}, SECOND, {}, "could go over the spending cap"),
        ({}, "openrouter/m", {}, "no stored key for openrouter"),
        ({}, "groq/unknown", {}, "no price for this model of groq"),
        ({}, SECOND, {"seed": 1, "logprobs": True}, "logprobs"),  # Groq has no such field
        ({}, "groq/says", {}, "groq refused the call with status 503"),
    ],
)
def test_a_backup_that_does_not_help(world, caps, backup, more, why):
    """The app gets the first problem, and hears why the backup did not help."""
    user = User(world, caps)
    user.choose("openai/says", backup)
    before = len(world.seen())
    answer = user.call("openai/says", wants(503, headers={"Retry-After": "7"}), **more)
    assert (answer.status_code, answer.headers["retry-after"], who(answer)) == (503, "7", None)
    problem = answer.json()["error"]
    assert problem["message"].startswith("openai refused the call with status 503.")
    assert f"The backup {backup} did not help: " in problem["message"]
    assert why in problem["message"]
    assert "fake-key" not in answer.text
    tries = 2 if backup == "groq/says" else 1
    assert len(world.seen()) - before == len(user.tries()) == tries


def test_the_database_fails_before_the_backup_is_found(world):
    """Then the first problem is still the answer."""
    user = User(world)
    user.choose("openai/says", SECOND)
    query(world.database, "ALTER VIEW current_fallbacks RENAME TO hidden")
    try:
        answer = user.call("openai/says", wants(503))
    finally:
        query(world.database, "ALTER VIEW hidden RENAME TO current_fallbacks")
    assert answer.status_code == 503
    assert answer.json()["error"]["message"] == "openai refused the call with status 503."


# Rule 4: at most two providers for a call.


def test_a_backup_of_a_backup_is_not_used(world):
    user = User(world)
    user.choose("openai/says", "groq/says")
    user.choose("groq/says", "nvidia/m")
    assert user.call("openai/says", wants(500)).status_code == 500
    assert [t["provider"] for t in user.tries()] == ["openai", "groq"]


# Rule 5: the answer says who gave it, and both tries are kept.


def test_the_record_keeps_both_tries(world):
    user = User(world)
    user.choose("openai/says", SECOND)
    answer = user.call()
    assert who(answer) == FIRST  # also without a switch
    user.call("openai/says", wants(500))
    alone, first, second = user.tries()
    assert (alone["backup_of"], first["backup_of"]) == (None, None)
    assert second["backup_of"] == first["id"]


def test_a_free_backup(world):
    user = User(world)
    for key in user.browser.get("/provider-keys").json():
        if key["provider"] == "groq":
            user.browser.post(f"/provider-keys/{key['id']}/cap", json={"free": True})
    user.choose("openai/says", "groq/any-model")
    assert who(user.call("openai/says", wants(500))) == "groq/any-model"
    first, second = user.tries()
    assert (second["backup_of"], second["charged_nanos"]) == (first["id"], 0)


# What the rules do not say.


def test_nobody_pays_for_a_second_answer_that_nobody_waits_for(world):
    user = User(world)
    user.choose("openai/silent", SECOND)
    body = json.dumps({"model": "openai/silent", "messages": HELLO}).encode()
    address = urlsplit(world.gateway)
    with socket.create_connection((address.hostname, address.port)) as caller:
        head = f"Host: x\r\nAuthorization: Bearer {user.app}\r\nContent-Type: application/json"
        length = f"Content-Length: {len(body)}"
        caller.sendall(f"POST /v1/chat/completions HTTP/1.1\r\n{head}\r\n{length}\r\n\r\n".encode())
        before = len(world.seen())
        caller.sendall(body)
        while len(world.seen()) == before:  # the provider has the call
            time.sleep(0.02)
    while not user.tries():
        time.sleep(0.02)
    # A later call goes through the same gateway, so the switch would have happened by now.
    assert user.call().status_code == 200
    assert [(t["provider"], t["status"]) for t in user.tries()] == [("openai", 504)] + [
        ("openai", 200)
    ]


def test_without_a_choice_no_other_provider_gets_the_text(world):
    user, other = User(world), User(world)
    other.choose("openai/says", SECOND)
    user.choose(FIRST, SECOND)  # for another model
    assert user.call("openai/says", wants(500)).status_code == 500
    assert [t["provider"] for t in user.tries()] == ["openai"]


# The list.


def test_choosing_and_removing(world):
    user = User(world)
    old = user.choose("openai/says", "nvidia/m")
    new = user.choose("openai/says", SECOND)
    assert user.browser.get("/fallbacks").json() == [
        {"id": new, "model": "openai/says", "backup": SECOND}
    ]
    assert user.browser.post(f"/fallbacks/{old}/remove").status_code == 404
    assert user.browser.post(f"/fallbacks/{new}/remove").status_code == 204
    assert user.browser.post(f"/fallbacks/{new}/remove").status_code == 404
    assert user.browser.get("/fallbacks").json() == []
    assert user.call("openai/says", wants(500)).status_code == 500
    log = "SELECT action, subject_id FROM audit_log WHERE workspace_id = $1 ORDER BY created_at"
    rows = [(r[0], str(r[1])) for r in world.fetch(log, user.workspace)]
    assert [row for row in rows if row[0].startswith("fallback")] == [
        ("fallback_set", old),
        ("fallback_set", new),
        ("fallback_removed", new),
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"backup": "openai/other"},  # not another provider
        {"backup": "unknown/m"},
        {"backup": "groq/"},
        {"backup": "groq"},
        {"backup": "groq/two words"},
        {"backup": "groq/gsk_a-key-in-the-wrong-field"},
        {"model": "m"},
        {"model": "openai/sk-a-key-in-the-wrong-field"},
        {"model": "openai/" + "x" * 181},
        {"backup": None},
        {"more": 1},
    ],
)
def test_a_choice_that_we_cannot_use(world, change):
    browser = somebody_new(world)
    answer = browser.post("/fallbacks", json={"model": FIRST, "backup": SECOND} | change)
    assert answer.status_code == 422
    assert browser.get("/fallbacks").json() == []


def test_the_programs_cannot_change_an_old_choice(world):
    for attack in ("DELETE FROM fallbacks", "UPDATE fallbacks SET backup = 'groq/x'"):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            query(world.ours, attack)
