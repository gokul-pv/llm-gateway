"""Delete an account, see what was changed, and the limit for changes."""

import asyncio
import secrets
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import asyncpg
import httpx2
import pytest

from backend.control.audit import CHANGES_A_DAY
from backend.control.sessions import hash_token
from backend.tests.customer import query
from backend.tests.database import dump, naming
from backend.tests.test_failover import FIRST, SECOND, TRIES, User, every_provider, wants
from backend.tests.test_gateway_keys import create
from backend.tests.test_login import IDS
from backend.tests.test_own_prices import set_price
from backend.tests.test_provider_keys import Both, somebody_new

WAITING = (
    "SELECT count(*) FROM pg_locks WHERE NOT granted AND pid IN "
    "(SELECT pid FROM pg_stat_activity WHERE datname = current_database())"
)
OPENAI_KEY = "SELECT id FROM provider_keys WHERE workspace_id = $1 AND provider = 'openai'"
NUMBER = "SELECT 1 FROM users WHERE github_id = $1"


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[Both]:
    with every_provider(postgres_server, app_user) as found:
        yield found


def rows_with(world, text: str) -> list[str]:
    return sorted(row for row in dump(world.database).splitlines() if text in row)


def test_nothing_of_a_deleted_account_stays(world):
    browser, other = world.browser(), User(world)
    browser.sign_in("ann")
    user = User(world, browser=browser)
    user.choose("openai/says", SECOND)
    set_price(browser, "own-model")
    limits = {"model": "gemini/g", "calls_a_day": 20}
    assert browser.post("/own-limits", json=limits).status_code == 201
    assert user.call("openai/says", wants(500)).status_code == 200
    assert user.call(n=2).status_code == 400
    other.call()
    others = rows_with(world, other.workspace)
    tables = {row.partition(":")[0] for row in rows_with(world, user.workspace)}
    assert tables == {
        *("workspaces", "users", "sessions", "gateway_keys", "provider_keys", "budgets"),
        *("calls", "audit_log", "own_prices", "fallbacks", "own_limits"),
    }
    assert world.fetch(NUMBER, IDS["ann"])
    assert rows_with(world, "ann@example.com")
    second = world.browser()
    second.http.cookies.set("session", browser.token())

    answer = browser.post("/account/delete")
    assert (answer.status_code, "session" in browser.http.cookies) == (204, False)
    assert second.me().status_code == 401
    assert user.call().status_code == 401
    (trace,) = rows_with(world, user.workspace)
    assert trace.startswith("deleted_accounts: ")
    assert not world.fetch(NUMBER, IDS["ann"])
    assert rows_with(world, "ann@example.com") == []
    assert rows_with(world, other.workspace) == others

    browser.sign_in("ann")
    assert browser.me().json()["workspace"] != user.workspace
    assert browser.get("/provider-keys").json() == []


def test_an_account_with_running_calls_can_be_deleted(world):
    """Calls and the deletion need the same rows, in another order."""
    user, end = User(world), Event()
    statuses = set()

    def keep_calling(stream: bool) -> None:
        while not end.is_set():
            statuses.add(user.call(stream=stream).status_code)

    with ThreadPoolExecutor(12) as pool:
        busy = [pool.submit(keep_calling, number % 2 == 0) for number in range(12)]
        try:
            while len(world.fetch(TRIES, user.workspace)) < 100:
                assert not any(each.done() for each in busy)
            answer = user.browser.post("/account/delete")
        finally:
            end.set()  # otherwise a failure here would leave the callers running for ever
        for each in busy:
            each.result()
    assert answer.status_code == 204
    assert 200 in statuses
    assert statuses <= {200, 401, 402, 404, 503}  # never a mistake of ours
    assert len(rows_with(world, user.workspace)) == 1


@pytest.mark.parametrize(("payment", "refused"), [({}, 402), ({"free": True}, 409)])
def test_calls_and_a_deletion_never_wait_for_each_other(world, payment, refused):
    """The deletion comes while a call is settled, and a new call comes during the deletion."""
    user = User(world)
    user.call()
    assert len(user.tries()) == 1
    mine = user.workspace
    world.fetch("UPDATE calls SET status = NULL WHERE workspace_id = $1", mine)  # not settled
    if payment:
        key = world.fetch(OPENAI_KEY, mine)[0]["id"]
        assert user.browser.post(f"/provider-keys/{key}/cap", json=payment).status_code == 204

    async def settle_meanwhile() -> tuple[httpx2.Response, httpx2.Response]:
        settling = await asyncpg.connect(world.database)
        try:
            # If the two do wait for each other, Postgres stops this one, and the test fails.
            await settling.execute("SET deadlock_timeout = '10ms'")
            async with settling.transaction():
                await settling.execute(
                    "SELECT 1 FROM calls WHERE workspace_id = $1 FOR UPDATE", mine
                )
                others = []
                for number, act in enumerate((delete, user.call), start=1):
                    others.append(asyncio.create_task(asyncio.to_thread(act)))
                    while await settling.fetchval(WAITING) < number:
                        assert not any(other.done() for other in others)
                        await asyncio.sleep(0.01)
                await settling.execute(
                    "UPDATE budgets SET spent_nanos = spent_nanos WHERE workspace_id = $1", mine
                )
            deletion, call = await asyncio.gather(*others)
            return deletion, call
        finally:
            await settling.close()

    def delete() -> httpx2.Response:
        return user.browser.post("/account/delete")

    deletion, call = asyncio.run(settle_meanwhile())
    assert (deletion.status_code, call.status_code) == (204, refused)  # its key is gone
    assert len(rows_with(world, mine)) == 1


def test_a_deletion_that_postgres_stops_is_tried_again(world):
    """A change of a key has a row that the deletion needs, and then needs one that the deletion
    has. Postgres ends that by stopping one of the two: here the deletion, because the change waits
    longer."""
    user = User(world)
    user.call()

    async def get_in_the_way() -> httpx2.Response:
        change = await asyncpg.connect(world.database)
        try:
            await change.execute("SET deadlock_timeout = '1min'")
            async with change.transaction():
                await change.execute(
                    "SELECT 1 FROM provider_keys WHERE workspace_id = $1 FOR NO KEY UPDATE", mine
                )
                deletion = asyncio.create_task(
                    asyncio.to_thread(user.browser.post, "/account/delete")
                )
                while not await change.fetchval(WAITING):
                    assert not deletion.done()
                    await asyncio.sleep(0.01)
                # As the new entry in the audit log does.
                await change.execute("SELECT 1 FROM workspaces WHERE id = $1 FOR KEY SHARE", mine)
            return await deletion
        finally:
            await change.close()

    mine = user.workspace
    assert asyncio.run(get_in_the_way()).status_code == 204
    assert len(rows_with(world, mine)) == 1


def test_a_logout_during_the_deletion_is_not_a_success(world):
    """Otherwise the page would say that everything is gone, and nothing is."""
    user = User(world)

    async def log_out_meanwhile() -> httpx2.Response:
        other = await asyncpg.connect(world.database)
        try:
            async with other.transaction():
                await other.execute("LOCK TABLE deleted_accounts IN EXCLUSIVE MODE")
                deletion = asyncio.create_task(
                    asyncio.to_thread(user.browser.post, "/account/delete")
                )
                while not await other.fetchval(WAITING):
                    assert not deletion.done()
                    await asyncio.sleep(0.01)
                await other.execute("DELETE FROM sessions WHERE workspace_id = $1", user.workspace)
            return await deletion
        finally:
            await other.close()

    assert asyncio.run(log_out_meanwhile()).status_code == 401
    rows = rows_with(world, user.workspace)
    assert any(row.startswith("workspaces: ") for row in rows)
    assert not any(row.startswith("deleted_accounts: ") for row in rows)


@pytest.mark.parametrize("expired", [False, True])
def test_the_function_needs_a_valid_session(world, expired):
    user = User(world)
    session = hash_token(user.browser.token())
    if expired:
        late = "UPDATE sessions SET expires_at = now() WHERE token_hash = $1"
        query(world.database, late, session)
    before = dump(world.database)
    query(world.ours, "SELECT delete_account($1)", session if expired else secrets.token_bytes(32))
    assert dump(world.database) == before


def test_the_programs_can_delete_only_through_the_function(world):
    for attack in ("DELETE FROM workspaces", "SELECT * FROM deleted_accounts"):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            query(naming(world.ours, "*"), attack)
    open_to_all = query(
        world.database,
        "SELECT count(*) AS n FROM pg_proc, aclexplode(proacl) "
        "WHERE proname = 'delete_account' AND grantee = 0",
    )
    assert open_to_all["n"] == 0


def test_every_entry_says_what_was_changed(world):
    browser = somebody_new(world)
    app = create(browser, "my app")["id"]
    browser.post(f"/gateway-keys/{app}/cancel")
    key = {"provider": "groq", "key": "fake-key-1111", "free": True}
    made = browser.post("/provider-keys", json=key).json()["id"]
    browser.post(f"/provider-keys/{made}/cap", json={"free": False, "cap_nanos": 5})
    price = set_price(browser, "own-model")
    browser.post(f"/own-prices/{price}/remove")
    chosen = browser.post("/fallbacks", json={"model": FIRST, "backup": SECOND}).json()["id"]
    browser.post(f"/fallbacks/{chosen}/remove")
    found = browser.get("/audit-log").json()
    assert [(entry["action"], entry["subject"]) for entry in reversed(found)] == [
        ("gateway_key_created", "my app"),
        ("gateway_key_cancelled", "my app"),
        ("provider_key_added", "groq"),
        ("provider_key_cap_changed", "groq"),
        ("own_price_set", "openai/own-model"),
        ("own_price_removed", "openai/own-model"),
        ("fallback_set", f"{FIRST} -> {SECOND}"),
        ("fallback_removed", f"{FIRST} -> {SECOND}"),
    ]


def test_the_limit_for_changes_in_a_day(world):
    browser = somebody_new(world)
    workspace = browser.me().json()["workspace"]
    first = create(browser)["id"]
    more = (
        "INSERT INTO audit_log (workspace_id, user_id, action, subject_id, created_at) "
        "SELECT workspace_id, id, 'own_price_set', id, now() - $2::interval "
        "FROM users, generate_series(1, $3) WHERE workspace_id = $1"
    )
    query(world.database, more, workspace, timedelta(hours=25), CHANGES_A_DAY)
    query(world.database, more, workspace, timedelta(hours=23), CHANGES_A_DAY - 2)
    last = create(browser)["id"]
    refused = browser.post("/gateway-keys", json={"name": "one too many"})
    assert (refused.status_code, "tomorrow" in refused.json()["detail"]) == (429, True)
    assert [key["id"] for key in browser.get("/gateway-keys").json()] == [first, last]
    # A stolen key can always be stopped.
    assert browser.post(f"/gateway-keys/{last}/cancel").status_code == 204
    create(somebody_new(world))  # somebody else is not affected
