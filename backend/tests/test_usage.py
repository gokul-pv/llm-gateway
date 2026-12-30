"""The numbers of the dashboard, compared with what the database says without our query."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

from backend.tests.customer import query
from backend.tests.test_failover import User, every_provider
from backend.tests.test_gateway_keys import create
from backend.tests.test_provider_keys import Both, somebody_new

EMPTY = {"calls": 0, "errors": 0, "cost_nanos": 0, "input_tokens": 0, "output_tokens": 0}


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[Both]:
    with every_provider(postgres_server, app_user) as found:
        yield found


def usage(browser, month: str | None = None) -> dict:
    """Without a month: this one."""
    answer = browser.get("/usage", params={"month": month} if month else {})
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
    found = usage(browser)
    today = now.date().isoformat()
    assert (found["first"], found["last"], found["since"]) == (today[:8] + "01", today, today)
    tokens = {"input_tokens": 80, "output_tokens": 40}
    assert found["total"] == {
        **{"calls": 8, "errors": 3, "cost_nanos": 33, "running": 1},
        **{"median_ms": 200, "p95_ms": 300},
        **tokens,
    }
    assert [day for day in found["days"] if day["calls"]] == [
        {"day": today, "calls": 8, "errors": 3, "cost_nanos": 33} | tokens
    ]
    about = {"cancelled": False}
    assert found["apps"] == [
        {"id": apps["chat"], "name": "chat", "calls": 6, "errors": 3, "cost_nanos": 21}
        | {"input_tokens": 60, "output_tokens": 30}
        | about,
        {"id": apps["shop"], "name": "shop", "calls": 2, "errors": 0, "cost_nanos": 12}
        | {"input_tokens": 20, "output_tokens": 10}
        | about,
    ]
    assert [(m["provider"], m["model"], m["calls"], m["median_ms"]) for m in found["models"]] == [
        ("openai", "a", 6, 100),
        ("groq", "b", 1, 200),
        (None, None, 1, None),
    ]
    assert [
        (m["day"], m["provider"], m["calls"], m["cost_nanos"]) for m in found["model_days"]
    ] == [
        (today, "openai", 6, 33),
        (today, "groq", 1, 0),
        (today, None, 1, 0),
    ]
    statuses = {row["status"]: row["calls"] for row in found["statuses"]}
    assert statuses == {200: 3, 404: 1, 499: 1, 502: 1, None: 2}


def test_each_month_has_its_own_days_in_utc(world):
    browser = somebody_new(world)
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    month = today.replace(day=1)
    before = (month - timedelta(days=1)).replace(day=1)
    second = timedelta(seconds=1)
    # Each has another cost, so a sum says exactly which calls are in it.
    times = {1: month, 2: month - second, 4: before, 8: before - second}
    calls = [("app", "openai", "a", 200, 1, cost, when) for cost, when in times.items()]
    add_calls(world, browser, *calls)
    for first, last, cost in ((month, today, 1), (before, month - second, 2 + 4)):
        found = usage(browser, f"{first:%Y-%m}")
        assert found["total"]["cost_nanos"] == cost
        assert [day["day"] for day in found["days"]] == [
            (first + timedelta(days=n)).date().isoformat() for n in range((last - first).days + 1)
        ]
        for kind in ("days", "model_days"):
            assert sum(row["cost_nanos"] for row in found[kind]) == cost
        assert found["since"] == (before - second).date().isoformat()  # also from other months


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
    for kind in ("apps", "models", "days", "model_days"):
        assert sum(row["cost_nanos"] for row in found[kind]) == truth["cost"], kind


def test_without_calls_there_is_still_an_answer(world):
    found = usage(somebody_new(world))
    assert found["total"].items() >= (EMPTY | {"running": 0, "median_ms": None}).items()
    assert all(day.items() >= EMPTY.items() for day in found["days"])
    assert found["apps"] == found["models"] == found["statuses"] == []


def test_a_month_that_has_not_begun_is_empty(world):
    found = usage(somebody_new(world), "2099-01")
    assert (found["total"]["calls"], found["days"], found["since"]) == (0, [], None)


@pytest.mark.parametrize("wrong", ["sk-secret", "2026-13", "2026-1", "0000-01", "2026-01-01"])
def test_an_unknown_month_is_refused(world, wrong):
    answer = somebody_new(world).get("/usage", params={"month": wrong})
    assert (answer.status_code, wrong in answer.text) == (422, False)
