"""Sign in, stay signed in and sign out, against a pretend GitHub."""

import asyncio
import contextlib
import http.client
import secrets
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from functools import partial
from urllib.parse import parse_qs, urlsplit

import asyncpg
import httpx2
import pytest
from fastapi import HTTPException

from backend.control.login import Attempts, network
from backend.shared.keys import public_key_text
from backend.tests.customer import PRIVATE_KEY
from backend.tests.database import dump, prepare
from backend.tests.pretend_github import CLIENT_ID, IDS, SECRET
from backend.tests.test_apps import DISCONNECT
from experiments.common.processes import (
    clean_env,
    free_port,
    get_json,
    new_database,
    on_postgres,
    running_app,
    start,
    stop,
)

PUBLIC = "http://127.0.0.1:1"  # what browsers would use; the tests know the real port
SAME = {"Origin": PUBLIC}

GATEWAY = "https://api.example.com"


def settings(database: str, github: str, public: str = PUBLIC) -> dict[str, str]:
    return {
        "LLM_GATEWAY_DATABASE_URL": database,
        "LLM_GATEWAY_PUBLIC_URL": public,
        "LLM_GATEWAY_GATEWAY_URL": GATEWAY,
        "LLM_GATEWAY_ENCRYPTION_KEY": public_key_text(PRIVATE_KEY.public_key()),
        "LLM_GATEWAY_GITHUB_CLIENT_ID": CLIENT_ID,
        "LLM_GATEWAY_GITHUB_CLIENT_SECRET": SECRET,
        "PRETEND_GITHUB": github,
    }


class Browser:
    """Keeps cookies like a browser, and lets the test look at every redirect.

    Each one has an address of its own, which a proxy would pass on like this.
    """

    def __init__(self, url: str, address: str = ""):
        address = address or f"10.{secrets.randbits(8)}.{secrets.randbits(8)}.{secrets.randbits(8)}"
        headers = {"X-Forwarded-For": address}
        self.http = httpx2.Client(base_url=url, follow_redirects=False, headers=headers)

    def get(self, path: str, **more) -> httpx2.Response:
        return self.http.get(path, **more)

    def at_github(self, person: str) -> str:
        """Start here, go to GitHub, and return the way back without taking it."""
        to_github = self.get("/login/github")
        assert to_github.status_code == 303
        back = httpx2.get(to_github.headers["location"], headers={"X-Person": person})
        assert back.headers["location"].startswith(f"{PUBLIC}/login/github/callback?")
        return back.headers["location"].removeprefix(PUBLIC)

    def sign_in(self, person: str) -> httpx2.Response:
        return self.get(self.at_github(person))

    def post(self, path: str, **more) -> httpx2.Response:
        return self.http.post(path, headers=SAME, **more)

    def me(self) -> httpx2.Response:
        return self.get("/me")

    def token(self) -> str:
        return self.http.cookies["session"]


@dataclass
class World:
    database: str  # for the test itself; the program uses "ours", with fewer rights
    ours: str
    github: str
    url: str

    def browser(self) -> Browser:
        return Browser(self.url)

    def fetch(self, sql: str, *values) -> list:
        async def send() -> list:
            connection = await asyncpg.connect(self.database)
            try:
                return await connection.fetch(sql, *values)
            finally:
                await connection.close()

        return asyncio.run(send())


@pytest.fixture(scope="module")
def github() -> Iterator[str]:
    with running_app("backend.tests.pretend_github:app") as url:
        yield url


@contextlib.contextmanager
def running_control(database: str, user: str, github: str, **more: str) -> Iterator[World]:
    ours = prepare(database, user)
    env = settings(ours, github) | more
    with running_app("backend.tests.pretend_control:app", 1, **env) as url:
        yield World(database, ours, github, url)


@pytest.fixture(scope="module")
def world(postgres_server, app_user, github) -> Iterator[World]:
    with (
        new_database(postgres_server) as database,
        running_control(database, app_user, github) as found,
    ):
        yield found


def test_first_login_makes_one_workspace_and_the_next_one_finds_it_again(world):
    first, second, other = world.browser(), world.browser(), world.browser()
    answer = first.sign_in("ann")
    assert (answer.status_code, answer.headers["location"]) == (303, f"{PUBLIC}/")
    second.sign_in("ann")
    other.sign_in("ben")
    assert first.me().status_code == 200
    assert first.me().json() == second.me().json() != other.me().json()
    rows = world.fetch("SELECT workspace_id FROM users WHERE github_id = $1", IDS["ann"])
    assert [str(row[0]) for row in rows] == [first.me().json()["workspace"]]


PHOTO = "https://avatars.githubusercontent.com/u/{}?v=4&s=96"


@pytest.mark.parametrize(
    ("person", "name", "email"),
    [
        ("ann", "Ann <b>Example</b>", "ann@example.com"),
        ("ben", "Ben", None),  # the address is not verified
        ("cat", None, None),  # GitHub's answer makes no sense
        ("dan", None, None),  # did not agree to show the address
    ],
)
def test_who_is_signed_in_is_shown(world, person, name, email):
    browser = world.browser()
    assert browser.sign_in(person).status_code == 303
    told = browser.me().json()
    shown = {each: told[each] for each in ("login", "name", "email", "photo")}
    photo = PHOTO.format(IDS[person])
    assert shown == {"login": person, "name": name, "email": email, "photo": photo}


def test_each_login_brings_the_profile_up_to_date(world):
    world.browser().sign_in("ann")
    world.fetch("UPDATE users SET login = 'old', name = 'Old', email = 'old@example.com'")
    browser = world.browser()
    browser.sign_in("ann")
    assert browser.me().json()["login"] == "ann"
    row = world.fetch("SELECT name, email FROM users WHERE github_id = $1", IDS["ann"])[0]
    assert tuple(row) == ("Ann <b>Example</b>", "ann@example.com")


async def let_two_wait_for_new_users(database: str, both_logins) -> list[httpx2.Response]:
    """Stop new users from being saved until two logins wait, then let both go on."""
    waiting = (
        "SELECT count(*) FROM pg_locks WHERE NOT granted AND database = "
        "(SELECT oid FROM pg_database WHERE datname = current_database())"
    )
    connection = await asyncpg.connect(database)
    try:
        async with asyncio.timeout(4), connection.transaction():
            await connection.execute("LOCK TABLE users IN SHARE MODE")  # reading still works
            answers = [asyncio.create_task(asyncio.to_thread(login)) for login in both_logins]
            while await connection.fetchval(waiting) < 2:
                await connection.execute("SELECT pg_sleep(0.02)")
    finally:
        await connection.close()
    return await asyncio.gather(*answers)


def test_two_first_logins_at_the_same_moment_make_one_workspace(world):
    before = world.fetch("SELECT count(*) FROM workspaces")[0][0]
    browsers = [world.browser(), world.browser()]
    logins = [partial(browser.get, browser.at_github("eve")) for browser in browsers]
    answers = asyncio.run(let_two_wait_for_new_users(world.database, logins))
    assert [answer.status_code for answer in answers] == [303, 303]
    assert len({browser.me().json()["workspace"] for browser in browsers}) == 1
    assert world.fetch("SELECT count(*) FROM workspaces")[0][0] == before + 1


def refused(browser: Browser, answer: httpx2.Response, status: int = 400) -> str:
    assert answer.status_code == status
    assert "session" not in browser.http.cookies
    assert browser.me().status_code == 401
    return answer.json()["detail"]


@pytest.mark.parametrize("state", ["&state=wrong", "&state=%C3%A9", "&state=", ""])
def test_a_wrong_or_missing_state_is_refused(world, state):
    browser = world.browser()
    way_back = browser.at_github("ann").partition("&state=")[0]
    assert "did not start in this browser" in refused(browser, browser.get(way_back + state))


def test_an_answer_for_another_browser_is_refused(world):
    """An attacker sends someone their own way back, to sign them in to the attacker's account."""
    way_back = world.browser().at_github("ben")
    victim = world.browser()
    assert "did not start in this browser" in refused(victim, victim.get(way_back))
    victim.at_github("ann")  # also when the victim has started a login too
    assert "did not start in this browser" in refused(victim, victim.get(way_back))


def test_an_empty_cookie_does_not_match_an_empty_state(world):
    browser = world.browser()
    answer = browser.get("/login/github/callback?code=x&state=", headers={"Cookie": "login=."})
    assert "did not start in this browser" in refused(browser, answer)


def test_a_code_works_once(world):
    browser = world.browser()
    way_back = browser.at_github("ann")
    attempt = {"Cookie": f"login={browser.http.cookies['login']}"}
    assert browser.get(way_back).status_code == 303

    # The same browser again: its cookie for this login is gone.
    again = browser.get(way_back)
    assert again.status_code == 400
    assert "did not start in this browser" in again.json()["detail"]
    # Someone who copied that cookie as well: GitHub refuses the code.
    thief = world.browser()
    answer = thief.get(way_back, headers=attempt)
    assert "already used" in refused(thief, answer)


def test_a_code_from_another_login_is_refused(world):
    """PKCE: a stolen code does not fit to the thief's own login."""
    stolen = parse_qs(urlsplit(world.browser().at_github("ann")).query)["code"][0]
    thief = world.browser()
    own = parse_qs(urlsplit(thief.at_github("ben")).query)["state"][0]
    answer = thief.get(f"/login/github/callback?code={stolen}&state={own}")
    assert "already used" in refused(thief, answer)


def test_saying_no_at_github_gives_a_clear_answer(world):
    browser = world.browser()
    state = parse_qs(urlsplit(browser.at_github("ann")).query)["state"][0]
    answer = browser.get(f"/login/github/callback?error=access_denied&state={state}")
    assert "did not allow" in refused(browser, answer)
    answer = browser.get(f"/login/github/callback?error=planted-text&state={state}")
    assert "planted" not in refused(browser, answer)


@pytest.mark.parametrize(
    ("person", "status"),
    [
        ("unverified", 400),
        ("unknown-error", 502),
        ("redirect", 502),
        ("not-json", 502),
        ("token-refused", 502),
        ("strange-id", 502),
    ],
)
def test_a_strange_answer_from_github_signs_nobody_in(world, person, status):
    browser = world.browser()
    assert "planted" not in refused(browser, browser.sign_in(person), status)
    assert get_json(f"{world.github}/seen") == []  # the secret did not follow a redirect


def test_login_cannot_send_people_to_another_website(world):
    evil = "https://evil.example"
    more = "&".join(f"{name}={evil}" for name in ("next", "redirect_uri", "return_to"))
    browser = world.browser()
    headers = {"Host": "evil.example", "X-Forwarded-Host": "evil.example", "Referer": evil}
    to_github = browser.get(f"/login/github?{more}", headers=headers).headers["location"]
    assert to_github.startswith(f"{world.github}/login/oauth/authorize?")
    assert "evil" not in to_github
    way_back = httpx2.get(to_github, headers={"X-Person": "ann"}).headers["location"]
    answer = browser.get(f"{way_back.removeprefix(PUBLIC)}&{more}", headers=headers)
    assert answer.headers["location"] == f"{PUBLIC}/"
    # A tidy-up redirect of the framework would use the caller's host name.
    assert browser.get("/me/", headers=headers).status_code == 404


def test_an_expired_session_is_refused_and_removed_at_the_next_login(world):
    browser = world.browser()
    browser.sign_in("ann")
    assert browser.me().status_code == 200
    expire = "UPDATE sessions SET expires_at = now() WHERE token_hash = sha256($1)"
    world.fetch(expire, browser.token().encode())
    assert browser.me().status_code == 401

    world.browser().sign_in("ann")
    assert world.fetch("SELECT 1 FROM sessions WHERE expires_at <= now()") == []


def test_an_ended_session_stops_at_once_and_others_go_on(world):
    browser, other = world.browser(), world.browser()
    browser.sign_in("ann")
    other.sign_in("ann")
    copied = {"Cookie": f"session={browser.token()}"}
    assert world.browser().get("/me", headers=copied).status_code == 200

    assert browser.http.post("/logout", headers=SAME).status_code == 204
    assert "session" not in browser.http.cookies
    assert world.browser().get("/me", headers=copied).status_code == 401
    assert other.me().status_code == 200


def test_a_new_login_ends_the_old_session_of_the_same_browser(world):
    browser = world.browser()
    browser.sign_in("ann")
    copied = {"Cookie": f"session={browser.token()}"}
    browser.sign_in("ben")
    assert world.browser().get("/me", headers=copied).status_code == 401


@pytest.mark.parametrize(
    "origin",
    [
        {},
        {"Origin": "null"},
        {"Origin": "https://evil.example"},
        {"Origin": PUBLIC + "2"},
        {"Origin": PUBLIC.replace("http", "https")},
    ],
)
def test_a_change_from_another_website_is_refused(world, origin):
    browser = world.browser()
    browser.sign_in("ann")
    answer = browser.http.post("/logout", headers=origin)
    assert answer.status_code == 403
    assert browser.me().status_code == 200


HTTPS = "https://gateway.example.com"


@pytest.fixture(scope="module")
def https_url(world) -> Iterator[str]:
    """The control API as it runs behind HTTPS, where the cookies have their strict names."""
    values = settings(world.ours, world.github, HTTPS)
    with running_app("backend.tests.pretend_control:app", 1, **values) as url:
        yield url


def https_cookies(url: str, person: str) -> tuple[str, str]:
    """Sign in, and return both cookies as the server sent them."""
    answer = httpx2.get(f"{url}/login/github")
    attempt = answer.headers["set-cookie"]
    back = httpx2.get(answer.headers["location"], headers={"X-Person": person})
    answer = httpx2.get(
        back.headers["location"].replace(HTTPS, url),
        headers={"Cookie": attempt.partition(";")[0]},
    )
    return attempt, answer.headers.get_list("set-cookie")[0]


def test_cookies_are_locked_down(https_url):
    attempt, session = https_cookies(https_url, "ann")
    for cookie, name, seconds in [(attempt, "login", 600), (session, "session", 86400)]:
        assert cookie.startswith(f"__Host-{name}=")
        assert {part.strip().lower() for part in cookie.split(";")[1:]} == {
            "httponly",
            "secure",
            "samesite=lax",
            "path=/",
            f"max-age={seconds}",
        }


@pytest.mark.parametrize("odd", ["\xa0", "\x85", "\x1c"])
def test_another_subdomain_cannot_plant_a_cookie(https_url, odd):
    """A browser does not see "__Host-" behind an odd byte, so it accepts such a cookie from
    evil.example.com. We must not read it as ours, for a session or for a started login."""

    def get(path: str, cookie: str) -> int:
        # Not httpx2: this sends the odd byte exactly as it is.
        connection = http.client.HTTPConnection(urlsplit(https_url).netloc, timeout=10)
        try:
            connection.request("GET", path, headers={"Cookie": cookie})
            return connection.getresponse().status
        finally:
            connection.close()

    attacker = https_cookies(https_url, "ben")[1].partition(";")[0]
    assert get("/me", attacker) == 200
    assert get("/me", odd + attacker) in (400, 401)

    answer = httpx2.get(f"{https_url}/login/github")
    attempt = answer.headers["set-cookie"].partition(";")[0]
    back = httpx2.get(answer.headers["location"], headers={"X-Person": "ben"})
    way_back = back.headers["location"].removeprefix(HTTPS)
    assert get(way_back, odd + attempt) == 400
    assert get(way_back, attempt) == 303  # the same without the odd byte works


def test_no_secret_in_logs_errors_or_the_database(database_url, app_user, github, capfd):
    """The server's own logs are on. Only its "trace" level, which prints whole requests, is not."""
    ours = prepare(database_url, app_user)
    port = free_port()
    program = [sys.executable, "-m", "uvicorn", "backend.tests.pretend_control:app"]
    process = start(
        [*program, "--port", str(port), "--log-level", "debug"],
        port,
        clean_env(**settings(ours, github)),
    )
    secrets, answers = [SECRET], []
    try:
        world = World(database_url, ours, github, f"http://127.0.0.1:{port}")
        for person in ("ann", "unknown-error", "not-json", "token-refused", "strange-id"):
            browser = world.browser()
            way_back = browser.at_github(person)
            secrets += browser.http.cookies["login"].split(".")
            secrets += parse_qs(urlsplit(way_back).query)["code"]
            answers += [browser.get(way_back), browser.get(way_back + "x")]
            if person == "ann":
                assert browser.me().status_code == 200
                secrets.append(browser.token())
        stored = dump(database_url)
    finally:
        stop(process)
    logged = "".join(capfd.readouterr())
    assert "Application startup complete" in logged  # we really see the server's log
    assert str(IDS["ann"]) in stored
    assert "ann@example.com" in stored
    assert "ann@example.com" not in logged
    shown = logged + stored + "".join(answer.text for answer in answers)
    assert "planted" not in shown
    assert [secret for secret in secrets if secret in shown] == []


def test_wrong_settings_at_github_are_logged_for_us(world, capfd):
    wrong = settings(world.ours, world.github)
    wrong["LLM_GATEWAY_GITHUB_CLIENT_SECRET"] = "planted-wrong"
    with running_app("backend.tests.pretend_control:app", 1, **wrong) as url:
        browser = Browser(url)
        refused(browser, browser.sign_in("ann"), 502)
    logged = capfd.readouterr().err
    assert "incorrect_client_credentials" in logged
    assert "planted" not in logged


def test_without_the_database_nobody_is_signed_in(postgres_server, database_url, app_user, github):
    ours = prepare(database_url, app_user)
    with running_app("backend.tests.pretend_control:app", 1, **settings(ours, github)) as url:
        browser = Browser(url)
        browser.sign_in("ann")
        assert browser.me().status_code == 200
        way_back = browser.at_github("ann")
        name = urlsplit(database_url).path[1:]
        assert name.startswith("llm_gateway_test_")
        on_postgres(postgres_server, f"ALTER DATABASE {name} ALLOW_CONNECTIONS false")
        on_postgres(postgres_server, DISCONNECT.format(name=name))
        assert browser.me().status_code == 503
        assert browser.get(way_back).status_code == 503


def test_one_address_cannot_sign_in_without_end(world):
    """Each finished attempt makes us ask GitHub, also with a code that is not real."""
    at_home = Browser(world.url, "2001:db8:1:1::1")
    for _ in range(Attempts.MOST):
        assert at_home.sign_in("ann").status_code == 303
    neighbour = Browser(world.url, "2001:db8:1:1:ffff::2")  # in the same network
    refused = neighbour.sign_in("ben")
    assert (refused.status_code, "session" in neighbour.http.cookies) == (429, False)
    assert "wait a minute" in refused.json()["detail"]
    assert Browser(world.url, "2001:db8:1:2::1").sign_in("ben").status_code == 303
    assert at_home.me().status_code == 200  # who is signed in stays signed in


def test_after_a_minute_an_address_can_sign_in_again(monkeypatch):
    now = 1000.0
    monkeypatch.setattr("backend.control.login.time.monotonic", lambda: now)
    attempts = Attempts()
    for _ in range(Attempts.MOST):
        attempts.one_more("a")
    now += Attempts.SECONDS - 1
    with pytest.raises(HTTPException):
        attempts.one_more("a")
    now += 1
    attempts.one_more("a")
    assert attempts.found == {"a": 1}


@pytest.mark.parametrize(
    ("address", "counted_as"),
    [
        ("192.0.2.1", "192.0.2.1"),
        ("::ffff:192.0.2.1", "192.0.2.1"),
        ("2001:db8:1:1::1", "2001:db8:1:1::/64"),
        ("not an address", "not an address"),
        ("", ""),
    ],
)
def test_what_counts_as_one_address(address, counted_as):
    assert network(address) == counted_as
