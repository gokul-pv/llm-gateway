"""What the page says about the limits of a provider, compared with real recorded answers."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

from backend.tests.customer import query
from backend.tests.record import files_of
from backend.tests.test_failover import every_provider
from backend.tests.test_gateway_keys import create
from backend.tests.test_logs import ON_GROQS_PAGE, replay_groqs_six
from backend.tests.test_provider_keys import Both, add, somebody_new

ADD = """
INSERT INTO calls (workspace_id, provider_key_id, gateway_key_id, provider, model, status,
    amount_nanos, charged_nanos, input_tokens, output_tokens, requests_left, requests_limit,
    created_at)
SELECT k.workspace_id, k.id, $2, k.provider, $3, 200, 0, 0, 10, 5, $4, $5, $6
FROM provider_keys k WHERE k.workspace_id = $1 AND k.provider = $7
"""


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[Both]:
    with every_provider(postgres_server, app_user) as found:
        yield found


def limits(browser) -> list[dict]:
    answer = browser.get("/rate-limits")
    assert answer.status_code == 200, answer.text
    return answer.json()


def said(name: str, header: str) -> int:
    about = json.loads(files_of(name, "groq")[0].read_bytes())
    return int(about["headers"][f"x-ratelimit-{header}"])


def test_the_numbers_are_groqs_own(world):
    """Each recording is a model here. After six calls Groq said 95 left, so our own count would
    have been wrong."""
    found = {row["model"]: row for row in limits(replay_groqs_six(world).browser)}
    assert set(found) == {f"recorded/{name}" for name in ON_GROQS_PAGE}
    for name, counted in ON_GROQS_PAGE.items():
        row = found[f"recorded/{name}"]
        assert (row["requests_limit"], row["tokens_limit"]) == (100, 8000)
        assert row["requests_left"] == said(name, "remaining-requests")
        assert row["tokens_left"] == said(name, "remaining-tokens")
        assert (row["requests_window"], row["tokens_window"]) == ("day", "minute")
        assert (row["most_calls"], row["most_tokens"]) == (1, sum(counted))
        assert row["at"]


def test_the_highest_minute_and_the_last_word_of_the_provider(world):
    browser = somebody_new(world)
    app = create(browser)["id"]
    for provider in ("openai", "gemini"):
        add(browser, provider=provider)
    workspace = browser.me().json()["workspace"]
    minute = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=10)

    def call(provider: str, model: str, when: datetime, left=None, limit=None) -> None:
        query(world.database, ADD, workspace, app, model, left, limit, when, provider)

    second = timedelta(seconds=1)
    for when in (minute, minute + 59 * second, minute + 60 * second):  # two and one
        call("openai", "a", when, 50, 60)
    call("openai", "a", minute + 61 * second)  # says nothing, so the last numbers stay
    call("openai", "a", minute + 62 * second, 40, 60)
    call("openai", "a", minute - timedelta(days=1), 1, 60)  # too old
    call("gemini", "g", minute)
    google, openai = limits(browser)
    assert (openai["most_calls"], openai["most_tokens"], openai["requests_left"]) == (3, 45, 40)
    assert openai["requests_window"] is None  # not in OpenAI's documents
    assert (google["model"], google["most_calls"], google["at"]) == ("g", 1, None)

    key = next(k for k in browser.get("/provider-keys").json() if k["provider"] == "gemini")
    browser.post(f"/provider-keys/{key['id']}/remove")
    assert [row["provider"] for row in limits(browser)] == ["openai"]


def test_somebody_else_sees_nothing_of_it(world):
    replay_groqs_six(world)
    assert limits(somebody_new(world)) == []


def test_limits_that_the_user_entered_are_compared_with_our_count(world):
    browser = somebody_new(world)
    app = create(browser)["id"]
    add(browser, provider="gemini")
    add(browser, provider="nvidia")
    workspace = browser.me().json()["workspace"]
    midnight = query(
        world.database, "SELECT date_trunc('day', now(), 'America/Los_Angeles') AS at"
    )["at"]
    before = midnight - timedelta(seconds=1)  # yesterday for Google, but in the last 24 hours
    now = datetime.now(UTC)
    calls = (
        ("gemini", now),
        ("gemini", now),
        ("nvidia", now),
        ("nvidia", now - timedelta(hours=23)),
    )
    for provider, when in calls:
        query(world.database, ADD, workspace, app, "a/m", None, None, when, provider)
    if before > now - timedelta(hours=23, minutes=59):
        query(world.database, ADD, workspace, app, "a/m", None, None, before, "gemini")

    for provider in ("gemini", "nvidia"):
        entered = {"model": f"{provider}/a/m", "calls_a_minute": 10, "calls_a_day": 20}
        assert browser.post("/own-limits", json=entered | {"calls_a_day": 5}).status_code == 201
        assert browser.post("/own-limits", json=entered).status_code == 201
    google, nvidia = limits(browser)
    assert (google["calls_a_minute"], google["tokens_a_minute"], google["calls_a_day"]) == (
        10,
        None,
        20,
    )
    assert google["calls_today"] == 2
    assert nvidia["calls_today"] == 2
    # Two calls with 10 tokens in and 5 out, unless a minute ended between them.
    assert google["most_limited_tokens"] * 3 == google["most_tokens"] * 2  # only input
    assert nvidia["most_limited_tokens"] == nvidia["most_tokens"] == 15

    assert browser.post(f"/own-limits/{google['own_limits']}/remove").status_code == 204
    assert browser.post(f"/own-limits/{google['own_limits']}/remove").status_code == 404
    google, _ = limits(browser)
    assert (google["own_limits"], google["calls_a_day"], google["calls_today"]) == (None, None, 2)
    actions = [each["action"] for each in browser.get("/audit-log").json()]
    assert actions[0] == "own_limits_removed"
    assert actions.count("own_limits_set") == 4


def test_entered_limits_show_before_the_first_call(world):
    browser = somebody_new(world)
    assert browser.post("/own-limits", json={"model": "gemini/g"}).status_code == 422
    for wrong in (0, -1, 1.5, "20", True, 10**13):
        sent = {"model": "gemini/g", "calls_a_day": wrong}
        assert browser.post("/own-limits", json=sent).status_code == 422
    sent = {"model": "gemini/g", "calls_a_day": 20}
    assert browser.post("/own-limits", json=sent).status_code == 201
    (row,) = limits(browser)
    assert (row["model"], row["calls_a_day"], row["calls_today"], row["at"]) == ("g", 20, 0, None)
