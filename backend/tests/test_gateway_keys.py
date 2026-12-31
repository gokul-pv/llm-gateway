"""Make, list and cancel gateway keys in the control API, and use them at the real gateway."""

import asyncio
import re
from collections.abc import Iterator
from functools import partial
from uuid import uuid4

import asyncpg
import httpx2
import pytest

from backend.control.body import BODY_LIMIT
from backend.tests.customer import add_customer, budget, gateway_settings, query
from backend.tests.database import dump
from backend.tests.test_first_call import HELLO
from backend.tests.test_login import SAME, Browser, World, running_control
from experiments.common.processes import new_database, running_app


@pytest.fixture(scope="module")
def github() -> Iterator[str]:
    with running_app("backend.tests.pretend_github:app") as url:
        yield url


@pytest.fixture(scope="module")
def world(postgres_server, app_user, github) -> Iterator[World]:
    with (
        new_database(postgres_server) as database,
        running_control(database, app_user, github) as found,
    ):
        yield found


@pytest.fixture(scope="module")
def gateway(world) -> Iterator[str]:
    """It uses the same database user as the control API."""
    with running_app("backend.tests.pretend_provider:app") as provider:
        settings = gateway_settings(world.ours, provider)
        with running_app("backend.tests.pretend_gateway:app", 1, **settings) as url:
            yield url


@pytest.fixture
def ann(world) -> Browser:
    browser = world.browser()
    browser.sign_in("ann")
    return browser


def create(browser: Browser, name: str = "my app") -> dict:
    answer = browser.post("/gateway-keys", json={"name": name})
    assert answer.status_code == 201, answer.text
    return answer.json()


def call(gateway: str, key: str) -> httpx2.Response:
    return httpx2.post(
        f"{gateway}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": "openai/m", "messages": HELLO},
    )


def log(world: World, subject: str) -> list[tuple]:
    rows = world.fetch(
        "SELECT a.action, a.workspace_id = k.workspace_id AND a.user_id = u.id "
        "FROM audit_log a JOIN gateway_keys k ON k.id = a.subject_id "
        "JOIN users u ON u.workspace_id = k.workspace_id "
        "WHERE a.subject_id = $1 ORDER BY a.created_at",
        subject,
    )
    return [tuple(row) for row in rows]


CREATED, CANCELLED = ("gateway_key_created", True), ("gateway_key_cancelled", True)


def test_a_new_key_has_a_shape_that_a_secret_scanner_can_find(ann):
    first, second = create(ann), create(ann)
    assert first["key"] != second["key"]
    for made in (first, second):
        assert re.fullmatch(r"llmgw_[0-9a-f]{64}", made["key"])  # 64 hex digits are 256 bits


def test_the_key_is_shown_once_and_is_not_in_a_database_dump(world, ann):
    made = create(ann, "shown once")
    secret = made["key"].removeprefix("llmgw_")
    listed = ann.get("/gateway-keys")
    assert made.pop("key") and made in listed.json()
    stored = dump(world.database)
    assert "shown once" in stored  # the dump really has this row
    # As text, as the bytes it stands for, and as Postgres prints the bytes of a text.
    for shape in (secret, secret.encode().hex()):
        assert shape not in stored
        assert shape not in listed.text


def test_a_cancelled_key_stops_at_once_and_its_name_stays(world, ann, gateway):
    made, other = create(ann, "old app"), create(ann, "other app")
    # 404: the key is accepted, and Ann has no provider key yet.
    assert call(gateway, made["key"]).status_code == 404

    assert ann.post(f"/gateway-keys/{made['id']}/cancel").status_code == 204
    answer = call(gateway, made["key"])
    assert (answer.status_code, answer.json()["error"]["code"]) == (401, "invalid_api_key")
    assert call(gateway, other["key"]).status_code == 404

    listed = {key["id"]: key for key in ann.get("/gateway-keys").json()}
    assert listed[made["id"]]["name"] == "old app"
    assert listed[made["id"]]["cancelled_at"]
    assert listed[other["id"]]["cancelled_at"] is None


def test_the_gateway_has_enough_rights_for_a_complete_call(world, gateway):
    customer = add_customer(world.database, 1_000_000_000)
    assert call(gateway, customer.gateway_key).status_code == 200
    found = budget(world.database, customer)
    assert found["spent_nanos"] > 0 and found["reserved_nanos"] == 0


def test_each_change_adds_exactly_one_entry_without_the_key(world, ann):
    made = create(ann)
    assert log(world, made["id"]) == [CREATED]
    for _ in range(2):  # cancelling again is no change
        assert ann.post(f"/gateway-keys/{made['id']}/cancel").status_code == 204
        assert log(world, made["id"]) == [CREATED, CANCELLED]


def test_cancelling_twice_at_the_same_moment_adds_one_entry(world, ann):
    made = create(ann)
    waiting = (
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )

    async def both() -> list[httpx2.Response]:
        """Hold the row until two requests wait for it, then let both go on."""
        connection = await asyncpg.connect(world.database)
        try:
            async with asyncio.timeout(4), connection.transaction():
                await connection.execute(
                    "SELECT 1 FROM gateway_keys WHERE id = $1 FOR UPDATE", made["id"]
                )
                cancel = partial(ann.post, f"/gateway-keys/{made['id']}/cancel")
                answers = [asyncio.create_task(asyncio.to_thread(cancel)) for _ in range(2)]
                while await connection.fetchval(waiting) < 2:
                    await connection.execute("SELECT pg_sleep(0.02)")
                    await connection.execute("SELECT pg_stat_clear_snapshot()")
        finally:
            await connection.close()
        return await asyncio.gather(*answers)

    assert [answer.status_code for answer in asyncio.run(both())] == [204, 204]
    assert log(world, made["id"]) == [CREATED, CANCELLED]


def test_without_an_entry_there_is_no_change(database_url, app_user, github):
    """The log refuses to take an entry: then the key is not made, or not cancelled."""
    with running_control(database_url, app_user, github) as world:
        browser = world.browser()
        browser.sign_in("ann")
        made = create(browser, "before")
        query(database_url, f"REVOKE INSERT ON audit_log FROM {app_user}")
        assert browser.post("/gateway-keys", json={"name": "after"}).status_code == 503
        assert browser.post(f"/gateway-keys/{made['id']}/cancel").status_code == 503
        made.pop("key")
        assert browser.get("/gateway-keys").json() == [made]  # not cancelled either


# Fixed names: tests that run in parallel must have the same name in every process.
@pytest.mark.parametrize(
    "key_id", [str(uuid4()), "00000000-0000-0000-0000-000000000000"], ids=["random", "zeros"]
)
def test_cancelling_an_unknown_key_changes_nothing(world, ann, key_id):
    before = world.fetch("SELECT count(*) FROM audit_log")
    assert ann.post(f"/gateway-keys/{key_id}/cancel").status_code == 404
    assert world.fetch("SELECT count(*) FROM audit_log") == before


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"planted",
        b"[]",
        b"{}",
        b'{"name": 5}',
        b'{"name": ""}',
        b'{"name": "   "}',
        b'{"name": "planted\\u0000"}',
        b'{"name": "planted\\nline"}',
        b'{"name": "planted\\ud800"}',
        b'{"name": "%s"}' % (b"planted" * 15),
        b'{"name": "planted", "workspace_id": "planted"}',
        b'{"name": "planted", "key": "planted"}',
    ],
)
def test_a_wrong_request_gets_a_clear_error_that_does_not_repeat_it(world, ann, body):
    before = dump(world.database)
    answer = ann.http.post("/gateway-keys", headers=SAME, content=body)
    assert answer.status_code == 422
    assert "name" in answer.json()["detail"]
    assert "planted" not in answer.text
    assert dump(world.database) == before


def test_the_size_of_a_request_is_limited(ann):
    just_fits = b'{"name": "a"}'.ljust(BODY_LIMIT)
    assert ann.http.post("/gateway-keys", headers=SAME, content=just_fits).status_code == 201
    # In parts, so nothing says in advance how much will come.
    too_large = iter([just_fits, b" "])
    assert ann.http.post("/gateway-keys", headers=SAME, content=too_large).status_code == 413


# The Persian word and the joined emoji need a character without a width inside them.
@pytest.mark.parametrize("name", ["Büro 1", "東京\u3000支店", "می\u200cخواهم", "👩\u200d💻"])
def test_a_name_may_use_any_language(ann, name):
    assert create(ann, f" {name} ")["name"] == name


def test_a_key_in_the_wrong_place_is_not_repeated(ann):
    answer = ann.post("/gateway-keys/llmgw_planted/cancel")
    assert answer.status_code == 422
    assert "planted" not in answer.text
