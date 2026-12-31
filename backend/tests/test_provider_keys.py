"""Add, replace and remove provider keys in the control API, and use them at the real gateway."""

import asyncio
import json
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from uuid import uuid4

import asyncpg
import httpx2
import pytest

from backend.control.provider_keys import MOST
from backend.control.sessions import hash_token
from backend.gateway.providers import PROVIDERS
from backend.tests.customer import add_customer, gateway_settings, query
from backend.tests.database import check_books, dump
from backend.tests.test_first_call import HELLO, REAL_COST
from backend.tests.test_gateway_keys import create
from backend.tests.test_login import SAME, Browser, World, running_control
from experiments.common.processes import get_json, new_database, running_app

CAP = 1_000_000  # nano-dollars: enough for one call of 1000 tokens, but not for two
PAID = {"provider": "openai", "key": "fake-key-1111", "free": False, "cap_nanos": CAP}
FREE = {"provider": "openai", "key": "fake-key-1111", "free": True}
MISSING = {"detail": "There is no such provider key."}


@dataclass
class Both(World):
    gateway: str
    provider: str

    def seen(self) -> list:
        return get_json(f"{self.provider}/seen")  # type: ignore[return-value]


@contextmanager
def both_programs(postgres_server: str, app_user: str) -> Iterator[Both]:
    """With the same database user. A stream takes about a second."""
    with (
        running_app("backend.tests.pretend_github:app") as github,
        new_database(postgres_server) as database,
        running_control(database, app_user, github) as control,
        running_app("backend.tests.pretend_provider:app", FAKE_CHUNK_GAP_MS="50") as provider,
        running_app(
            "backend.tests.pretend_gateway:app", 1, **gateway_settings(control.ours, provider)
        ) as gateway,
    ):
        add_customer(database, 1)  # only for the prices
        yield Both(database, control.ours, github, control.url, gateway, provider)
        check_books(database)


def somebody_new(world: World) -> Browser:
    """Already signed in."""
    token = secrets.token_urlsafe(32)
    query(
        world.database,
        "WITH w AS (INSERT INTO workspaces DEFAULT VALUES RETURNING id), "
        "u AS (INSERT INTO users (workspace_id, github_id, login) "
        "SELECT id, $1, 'somebody' FROM w RETURNING *) "
        "INSERT INTO sessions (token_hash, user_id, workspace_id, expires_at) "
        "SELECT $2, id, workspace_id, now() + interval '1 hour' FROM u",
        secrets.randbits(60),
        hash_token(token),
    )
    browser = world.browser()
    browser.http.cookies.set("session", token)
    return browser


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[Both]:
    with both_programs(postgres_server, app_user) as found:
        yield found


@pytest.fixture
def user(world) -> Browser:
    return somebody_new(world)


def add(browser: Browser, body: dict = PAID, **change) -> dict:
    answer = browser.post("/provider-keys", json=body | change)
    assert answer.status_code == 201, answer.text
    return answer.json()


def change(browser: Browser, made: dict, what: str, body: dict | None = None) -> None:
    answer = browser.post(f"/provider-keys/{made['id']}/{what}", json=body)
    assert (answer.status_code, answer.text) == (204, "")


def listed(browser: Browser) -> dict:
    (only,) = browser.get("/provider-keys").json()
    return only


def fresh_key(browser: Browser, **more) -> dict:
    for old in browser.get("/provider-keys").json():
        change(browser, old, "remove")
    return add(browser, **more)


def entries(world: World, made: dict) -> list[str]:
    """What the log says about this key. Each entry must name the right user and workspace."""
    rows = world.fetch(
        "SELECT a.action FROM audit_log a "
        "JOIN provider_keys k ON k.id = a.subject_id AND k.workspace_id = a.workspace_id "
        "JOIN users u ON u.id = a.user_id AND u.workspace_id = a.workspace_id "
        "WHERE a.subject_id = $1 ORDER BY a.created_at",
        made["id"],
    )
    return [row[0].removeprefix("provider_key_") for row in rows]


def call(world: Both, app: str, model: str = "m") -> httpx2.Response:
    return httpx2.post(
        f"{world.gateway}/v1/chat/completions",
        headers={"Authorization": f"Bearer {app}"},
        json={"model": f"openai/{model}", "messages": HELLO, "max_tokens": 1000},
    )


def outcome(answer: httpx2.Response) -> tuple[int, str | None]:
    return answer.status_code, answer.json().get("error", {}).get("code")


OK, FULL = (200, None), (402, "spending_cap_reached")


def test_an_added_key_is_used_and_only_its_last_four_characters_are_shown(world, user):
    app = create(user)["key"]
    assert outcome(call(world, app)) == (404, "provider_key_missing")
    made = add(user, key="fake-key-planted-ab9z")
    assert made == {
        "id": made["id"],
        "provider": "openai",
        "last_four": "ab9z",
        "removed": False,
        "free": False,
        "cap_nanos": CAP,
        "spent_nanos": 0,
        "reserved_nanos": 0,
        "notice": None,
    }
    assert outcome(call(world, app)) == OK
    assert world.seen()[-1]["authorization"] == "Bearer fake-key-planted-ab9z"
    assert listed(user) == made | {"spent_nanos": REAL_COST}


def test_the_owner_sees_what_the_provider_said_about_its_limits(world, user):
    app = create(user)["key"]
    add(user, FREE)
    assert user.get("/rate-limits").json() == []  # not known before the first call
    for left in ("7", "6", None):  # the last answer says nothing about it
        headers = {"x-ratelimit-remaining-requests": left, "x-ratelimit-limit-requests": "10"}
        wanted = {"status": 200, "body": '{"choices": []}', "headers": headers if left else {}}
        question = {"role": "user", "content": json.dumps(wanted)}
        answer = httpx2.post(
            f"{world.gateway}/v1/chat/completions",
            headers={"Authorization": f"Bearer {app}"},
            json={"model": "openai/says", "messages": [question]},
        )
        assert answer.status_code == 200
    (found,) = user.get("/rate-limits").json()
    assert (found["requests_left"], found["requests_limit"]) == (6, 10)
    assert (found["tokens_left"], found["model"]) == (None, "says")

    query(world.database, "UPDATE calls SET created_at = now() - interval '2 days'")
    assert user.get("/rate-limits").json() == []  # too old to say anything about now


@pytest.mark.parametrize("provider", PROVIDERS)
def test_every_provider_of_the_gateway_can_be_added(user, provider):
    assert add(user, provider=provider)["provider"] == provider


@pytest.mark.parametrize(
    "way_around",
    [
        "remove and add",
        "remove and add as free, then paid",
        "free and back",
        "replace",
        "the same cap again",
    ],
)
def test_nothing_starts_a_cap_from_zero(world, user, way_around):
    app, made = create(user)["key"], add(user)
    assert outcome(call(world, app)) == OK
    assert outcome(call(world, app)) == FULL
    paid = {"free": False, "cap_nanos": CAP}
    match way_around:
        case "remove and add":
            change(user, made, "remove")
            assert add(user)["id"] == made["id"]
        case "remove and add as free, then paid":
            change(user, made, "remove")
            assert add(user, FREE)["spent_nanos"] == REAL_COST
            change(user, made, "cap", paid)
        case "free and back":
            change(user, made, "cap", {"free": True})
            change(user, made, "cap", paid)
        case "replace":
            change(user, made, "replace", {"key": "fake-key-2222"})
        case "the same cap again":
            change(user, made, "cap", paid)
    assert outcome(call(world, app)) == FULL
    found = listed(user)
    assert (found["cap_nanos"], found["spent_nanos"]) == (CAP, REAL_COST)
    # And the cap is really what stopped it.
    change(user, made, "cap", {"free": False, "cap_nanos": 2 * CAP})
    assert outcome(call(world, app)) == OK


def test_a_removed_key_is_gone_at_once_but_its_costs_stay(world, user):
    app, made = create(user)["key"], add(user)
    assert outcome(call(world, app)) == OK
    change(user, made, "remove")
    assert outcome(call(world, app)) == (404, "provider_key_missing")
    found = listed(user)
    assert (found["removed"], found["last_four"], found["spent_nanos"]) == (True, "", REAL_COST)
    row = query(world.database, "SELECT encrypted_key FROM provider_keys WHERE id = $1", made["id"])
    assert row == {"encrypted_key": None}


@contextmanager
def running_call(world: Both, app: str) -> Iterator[Iterator[str]]:
    """A stream whose first piece has arrived."""
    body = {"model": "openai/m", "messages": HELLO, "max_tokens": 1000, "stream": True}
    headers = {"Authorization": f"Bearer {app}"}
    url = f"{world.gateway}/v1/chat/completions"
    with httpx2.stream("POST", url, headers=headers, json=body) as answer:
        pieces = answer.iter_lines()
        assert next(pieces).startswith("data:")
        yield pieces


@pytest.mark.parametrize("what", ["remove", "remove and add", "replace", "free"])
def test_a_running_call_is_finished_and_charged(world, user, what):
    app, made = create(user)["key"], add(user)
    with running_call(world, app) as pieces:
        if what == "free":
            change(user, made, "cap", {"free": True})
        elif what == "replace":
            change(user, made, "replace", {"key": "fake-key-2222"})
        else:
            change(user, made, "remove")
        if what == "remove and add":
            add(user)
        assert listed(user)["reserved_nanos"] > 0  # it really was still running
        assert "data: [DONE]" in list(pieces)

    deadline = time.monotonic() + 5  # a stream settles just after its last piece
    while listed(user)["reserved_nanos"]:
        assert time.monotonic() < deadline, "the reservation was never settled"
        time.sleep(0.02)
    assert listed(user)["spent_nanos"] == REAL_COST


def test_a_free_key_works_and_says_that_nothing_protects_it(world, user):
    app, made = create(user)["key"], add(user, FREE)
    assert made["free"] and made["cap_nanos"] is None
    assert "no spending cap" in made["notice"] and "cannot notice or stop" in made["notice"]
    assert outcome(call(world, app)) == OK
    assert outcome(call(world, app, "no-price")) == OK
    sql = "SELECT count(*) AS n, sum(charged_nanos) AS nanos, sum(output_tokens) AS tokens "
    sql += "FROM calls WHERE provider_key_id = $1 AND status = 200"
    assert query(world.database, sql, made["id"]) == {"n": 2, "nanos": 0, "tokens": 2000}
    assert listed(user) == made


def test_a_paid_key_that_was_free_needs_a_price_and_a_cap(world, user):
    app, made = create(user)["key"], add(user, FREE)
    assert outcome(call(world, app, "no-price")) == OK
    change(user, made, "cap", {"free": False, "cap_nanos": CAP})
    assert outcome(call(world, app, "no-price")) == (400, "model_without_price")
    assert outcome(call(world, app)) == OK
    assert outcome(call(world, app)) == FULL
    # Marking it free again opens it, because the owner says so, but the spending stays.
    change(user, made, "cap", {"free": True})
    assert outcome(call(world, app)) == OK
    assert listed(user)["spent_nanos"] == REAL_COST


def test_a_paid_key_without_a_budget_is_refused(world, user):
    """The control API never makes one, but the gateway does not rely on that."""
    app, made = create(user)["key"], add(user, FREE)
    query(world.database, "UPDATE provider_keys SET free = false WHERE id = $1", made["id"])
    before = len(world.seen())
    assert outcome(call(world, app)) == FULL
    assert len(world.seen()) == before


@pytest.mark.parametrize("what", ["free = false", "encrypted_key = NULL"])
def test_a_free_key_that_becomes_paid_or_is_removed_while_a_call_starts(world, user, what):
    """The call has read "free", but the change comes first. So nothing may be sent."""
    app, made = create(user)["key"], add(user, FREE)
    before = len(world.seen())

    async def change_in_between() -> httpx2.Response:
        connection = await asyncpg.connect(world.database)
        try:
            async with asyncio.timeout(4), connection.transaction():
                me = await connection.fetchval("SELECT pg_backend_pid()")
                sql = f"UPDATE provider_keys SET {what} WHERE id = $1"  # noqa: S608  from the list
                await connection.execute(sql, made["id"])
                answer = asyncio.create_task(asyncio.to_thread(call, world, app))
                waits = (
                    "SELECT count(*) FROM pg_stat_activity WHERE $1 = ANY(pg_blocking_pids(pid))"
                )
                while not await connection.fetchval(waits, me):
                    await connection.execute("SELECT pg_sleep(0.02)")
        finally:
            await connection.close()
        return await answer

    assert outcome(asyncio.run(change_in_between())) == (409, "provider_key_changed")
    assert len(world.seen()) == before


def test_a_call_and_a_new_cap_do_not_block_each_other(world, user):
    """Both use the rows of the key and of its budget. In opposite order, one of them would fail."""
    app, made = create(user)["key"], add(user)

    async def both() -> httpx2.Response:
        """Hold the budget until the call waits for it, and then the change too."""
        connection = await asyncpg.connect(world.database)
        waiting = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
        waiting += "AND cardinality(pg_blocking_pids(pid)) > 0"
        try:
            async with asyncio.timeout(4), connection.transaction():
                sql = "UPDATE budgets SET cap_nanos = cap_nanos WHERE provider_key_id = $1"
                await connection.execute(sql, made["id"])
                first = asyncio.create_task(asyncio.to_thread(call, world, app))
                while await connection.fetchval(waiting) < 1:
                    await connection.execute("SELECT pg_sleep(0.02)")
                more = {"free": False, "cap_nanos": 2 * CAP}
                second = asyncio.create_task(asyncio.to_thread(change, user, made, "cap", more))
                while await connection.fetchval(waiting) < 2:
                    await connection.execute("SELECT pg_sleep(0.02)")
        finally:
            await connection.close()
        await second
        return await first

    assert outcome(asyncio.run(both())) == OK
    assert (listed(user)["cap_nanos"], listed(user)["spent_nanos"]) == (2 * CAP, REAL_COST)


def test_a_running_free_call_stays_free_and_the_next_one_is_paid(world, user):
    app, made = create(user)["key"], add(user, FREE)
    with running_call(world, app) as pieces:
        change(user, made, "cap", {"free": False, "cap_nanos": 1})
        assert outcome(call(world, app)) == FULL
        assert "data: [DONE]" in list(pieces)
    found = listed(user)
    assert (found["spent_nanos"], found["reserved_nanos"]) == (0, 0)


def test_a_second_key_for_a_provider_is_refused(world, user):
    made = add(user)
    answer = user.post("/provider-keys", json=PAID | {"key": "fake-key-2222", "cap_nanos": 5})
    assert answer.status_code == 409
    assert listed(user) == made
    assert entries(world, made) == ["added"]


def test_each_change_adds_exactly_one_entry(world, user):
    made = add(user)
    more = {"free": False, "cap_nanos": CAP + 1}
    steps: list[tuple[str, dict | None, str | None]] = [
        ("replace", {"key": "fake-key-2222"}, "replaced"),
        ("cap", more, "cap_changed"),
        ("cap", more, None),  # the same again is no change
        ("cap", {"free": True}, "cap_changed"),
        ("cap", {"free": True}, None),
        ("cap", more, "cap_changed"),  # the same cap as before, but free in between
        ("remove", None, "removed"),
        ("remove", None, None),
    ]
    for what, body, entry in steps:
        before = entries(world, made)
        change(user, made, what, body)
        assert entries(world, made) == before + ([entry] if entry else [])
    add(user)
    assert entries(world, made)[-1] == "added"


def test_without_an_entry_there_is_no_change(database_url, app_user, world):
    with running_control(database_url, app_user, world.github) as control:
        browser = control.browser()
        browser.sign_in("ann")
        made = add(browser)
        price = {"provider": "openai", "model": "new"} | {
            "input_nanos_per_million": 1,
            "output_nanos_per_million": 1,
        }
        own = browser.post("/own-prices", json=price).json()["id"]
        query(database_url, f"REVOKE INSERT ON audit_log FROM {app_user}")
        before = dump(database_url)
        for path, body in [
            (f"/provider-keys/{made['id']}/replace", {"key": "fake-key-2222"}),
            (f"/provider-keys/{made['id']}/cap", {"free": False, "cap_nanos": 5}),
            (f"/provider-keys/{made['id']}/cap", {"free": True}),
            (f"/provider-keys/{made['id']}/remove", None),
            ("/own-prices", price),
            (f"/own-prices/{own}/remove", None),
        ]:
            answer = browser.post(path, json=body)
            assert answer.status_code == 503
        browser.sign_in("ben")
        assert browser.post("/provider-keys", json=PAID).status_code == 503
        kept = [line for line in before.splitlines() if line.startswith("provider_keys")]
        assert [
            line for line in dump(database_url).splitlines() if line.startswith("provider_keys")
        ] == kept
        browser.sign_in("ann")
        assert listed(browser) == made


@pytest.mark.parametrize("what", ["add", "remove", "cap"])
def test_twice_at_the_same_moment_is_one_change(world, user, what):
    if what == "add":
        send = partial(user.post, "/provider-keys", json=PAID)
    else:
        made = add(user)
        body = {"free": False, "cap_nanos": 5} if what == "cap" else None
        send = partial(user.post, f"/provider-keys/{made['id']}/{what}", json=body)

    async def both() -> list[httpx2.Response]:
        """Stop all changes to the table until two requests wait, then let both go on."""
        connection = await asyncpg.connect(world.database)
        try:
            async with asyncio.timeout(4), connection.transaction():
                await connection.execute("LOCK TABLE provider_keys IN EXCLUSIVE MODE")
                answers = [asyncio.create_task(asyncio.to_thread(send)) for _ in range(2)]
                waiting = "SELECT count(*) FROM pg_locks WHERE NOT granted"
                waiting += " AND relation = 'provider_keys'::regclass"
                while await connection.fetchval(waiting) < 2:
                    await connection.execute("SELECT pg_sleep(0.02)")
        finally:
            await connection.close()
        return await asyncio.gather(*answers)

    statuses = sorted(answer.status_code for answer in asyncio.run(both()))
    assert statuses == ([201, 409] if what == "add" else [204, 204])
    expected = {"add": ["added"], "remove": ["added", "removed"], "cap": ["added", "cap_changed"]}
    assert entries(world, listed(user)) == expected[what]


@pytest.mark.parametrize("what", ["replace", "cap", "remove"])
def test_an_unknown_key_changes_nothing(world, user, what):
    bodies: dict = {"replace": {"key": "fake-key-2222"}, "cap": {"free": True}, "remove": None}
    removed = add(user)["id"]
    change(user, {"id": removed}, "remove")
    # Removing a removed one again succeeds; the other two would bring it back in parts.
    for key_id in [str(uuid4())] + ([removed] if what != "remove" else []):
        before = dump(world.database)
        answer = user.post(f"/provider-keys/{key_id}/{what}", json=bodies[what])
        assert (answer.status_code, answer.json()) == (404, MISSING)
        assert dump(world.database) == before


@pytest.mark.parametrize(
    "wrong",
    [
        {"free": False, "cap_nanos": None},  # a paid key without a cap
        {"free": None},
        {"free": True},  # with a cap that nobody would keep
        {"free": "true"},
        {"cap_nanos": 0},
        {"cap_nanos": -1},
        {"cap_nanos": 1.5},
        {"cap_nanos": True},
        {"cap_nanos": "5"},
        {"cap_nanos": MOST + 1},
        {"cap_nanos": 10**30},
        {"provider": "unknown"},
        {"provider": "https://example.com"},
        {"provider": None},
        {"key": ""},
        {"key": "short"},
        {"key": "fake-key-1111\r\nHost: evil"},
        {"key": 5},
        {"workspace_id": str(uuid4())},
        {"spent_nanos": 0},
    ],
)
def test_a_wrong_request_changes_nothing_and_gets_a_clear_error(world, user, wrong):
    before = dump(world.database)
    answer = user.post("/provider-keys", json=PAID | wrong)
    assert answer.status_code == 422
    assert "A paid key needs a cap" in answer.json()["detail"]
    assert dump(world.database) == before


# Sorted, because a set has no fixed order and each parallel process must use the same names.
@pytest.mark.parametrize(
    "left_out",
    [*[{name} for name in PAID], {"free", "cap_nanos"}],
    ids=lambda names: " and ".join(sorted(names)),
)
def test_a_missing_field_is_refused(world, user, left_out):
    """Above all: a forgotten cap or a forgotten "free" never makes a key without a limit."""
    body = {name: value for name, value in PAID.items() if name not in left_out}
    assert user.post("/provider-keys", json=body).status_code == 422
    assert user.get("/provider-keys").json() == []


def test_the_largest_cap_works(world, user):
    app, made = create(user)["key"], add(user, cap_nanos=MOST)
    assert made["cap_nanos"] == MOST
    assert outcome(call(world, app)) == OK


def test_the_size_of_a_request_is_limited(user):
    too_large = json.dumps(PAID).encode().ljust(10_001)
    assert user.http.post("/provider-keys", headers=SAME, content=too_large).status_code == 413
