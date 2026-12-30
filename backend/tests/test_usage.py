"""The numbers of the dashboard, compared with what the database says without our query."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

from backend.tests.customer import query
from backend.tests.test_failover import User, every_provider
from backend.tests.test_gateway_keys import create
from backend.tests.test_provider_keys import Both, somebody_new

EMPTY = {"calls": 0, "errors": 0, "cost_nanos": 0}


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[Both]:
    with every_provider(postgres_server, app_user) as found:
        yield found


def usage(browser, period: str = "month") -> dict:
    answer = browser.get("/usage", params={"period": period})
    assert answer.status_code == 200, answer.text
    return answer.json()


ADD = """
INSERT INTO calls (workspace_id, gateway_key_id, provider, model, status, delay_ms, amount_nanos,
    charged_nanos, input_tokens, output_tokens, created_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
"""


def add_calls(world: Both, browser, *calls: tuple) -> dict[str, str]:
    """Each: app, provider, model, status, delay, cost and when. Returns the ids of the apps."""
    workspace = browser.me().json()["workspace"]
    names = dict.fromkeys(call[0] for call in calls)
    apps = {name: create(browser, name)["id"] for name in names}
    for app, provider, model, status, delay, cost, when in calls:
        values = (workspace, apps[app], provider, model, status, delay, 9, cost, 10, 5, when)
        query(world.database, ADD, *values)
    return apps


def test_all_sums(world):
    browser, now = somebody_new(world), datetime.now(UTC)
    apps = add_calls(
        world,
        browser,
        ("shop", "openai", "a", 200, 100, 7, now),
        ("shop", "openai", "a", 200, 300, 5, now),
        ("chat", "openai", "a", 502, 900, 3, now),
        ("chat", "groq", "b", 200, 200, 0, now),
        ("chat", None, None, 404, 1, 0, now),
        ("chat", "openai", "a", 499, 50, 9, now),  # the app left: not an error
        ("chat", "openai", "a", None, None, 9, now),  # nobody finished it
        ("chat", "openai", "a", None, None, None, now),  # running
    )
    found = usage(browser, "today")
    today = now.date().isoformat()
    assert (found["first"], found["last"]) == (today, today)
    assert found["total"] == {
        **{"calls": 8, "errors": 3, "cost_nanos": 33, "running": 1},
        **{"input_tokens": 80, "output_tokens": 40, "median_ms": 200, "p95_ms": 300},
    }
    assert found["days"] == [{"day": today, "calls": 8, "errors": 3, "cost_nanos": 33}]
    about = {"cancelled": False}
    assert found["apps"] == [
        {"id": apps["chat"], "name": "chat", "calls": 6, "errors": 3, "cost_nanos": 21} | about,
        {"id": apps["shop"], "name": "shop", "calls": 2, "errors": 0, "cost_nanos": 12} | about,
    ]
    assert [(m["provider"], m["model"], m["calls"], m["median_ms"]) for m in found["models"]] == [
        ("openai", "a", 6, 100),
        ("groq", "b", 1, 200),
        (None, None, 1, None),
    ]
    statuses = {row["status"]: row["calls"] for row in found["statuses"]}
    assert statuses == {200: 3, 404: 1, 499: 1, 502: 1, None: 2}


def test_each_period_has_its_own_days_in_utc(world):
    browser = somebody_new(world)
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    month = midnight.replace(day=1)
    before = (month - timedelta(days=1)).replace(day=1)
    second = timedelta(seconds=1)
    # Each has another cost, so a sum says exactly which calls are in it.
    times = {
        1: midnight,
        2: midnight - second,
        4: midnight - timedelta(days=6),
        8: midnight - timedelta(days=6) - second,
        16: month,
        32: month - second,
        64: before,
        128: before - second,
    }
    calls = [("app", "openai", "a", 200, 1, cost, when) for cost, when in times.items()]
    add_calls(world, browser, *calls)
    periods = {
        "today": (midnight, midnight),
        "week": (midnight - timedelta(days=6), midnight),
        "month": (month, midnight),
        "last-month": (before, month - timedelta(days=1)),
    }
    for period, (first, last) in periods.items():
        found = usage(browser, period)
        inside = sum(c for c, t in times.items() if first <= t < last + timedelta(days=1))
        assert found["total"]["cost_nanos"] == inside, period
        assert [day["day"] for day in found["days"]] == [
            (first + timedelta(days=n)).date().isoformat() for n in range((last - first).days + 1)
        ]
        assert sum(day["cost_nanos"] for day in found["days"]) == inside


def test_real_calls_agree_with_the_budget_and_the_database(world):
    user = User(world)
    for n in (1, 1, 2):  # the last one is refused: only one answer for each call
        user.call(n=n)
    found = usage(user.browser)
    spent = sum(key["spent_nanos"] for key in user.browser.get("/provider-keys").json())
    truth = query(
        world.database,
        "SELECT count(*) AS calls, sum(charged_nanos)::bigint AS cost FROM calls "
        "WHERE workspace_id = $1",
        user.workspace,
    )
    assert found["total"]["cost_nanos"] == spent == truth["cost"] > 0
    assert (found["total"]["calls"], found["total"]["errors"]) == (truth["calls"], 1)
    for kind in ("apps", "models", "days"):
        assert sum(row["cost_nanos"] for row in found[kind]) == truth["cost"], kind


def test_without_calls_there_is_still_an_answer(world):
    found = usage(somebody_new(world))
    assert found["total"].items() >= (EMPTY | {"running": 0, "median_ms": None}).items()
    assert all(day.items() >= EMPTY.items() for day in found["days"])
    assert found["apps"] == found["models"] == found["statuses"] == []


def test_an_unknown_period_is_refused(world):
    answer = somebody_new(world).get("/usage", params={"period": "sk-secret"})
    assert (answer.status_code, "sk-secret" in answer.text) == (422, False)
