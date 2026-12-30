"""Short steps of time, compared with Groq's own page and with the list of calls."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

from backend.tests.test_failover import every_provider
from backend.tests.test_logs import logs, replay_groqs_six
from backend.tests.test_provider_keys import Both, somebody_new
from backend.tests.test_usage import add_calls


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[Both]:
    with every_provider(postgres_server, app_user) as found:
        yield found


def metrics(browser, **asked) -> dict:
    answer = browser.get("/metrics", params=asked)
    assert answer.status_code == 200, answer.text
    return answer.json()


def total(rows: list[dict], name: str = "calls") -> int:
    return sum(row[name] for row in rows)


@pytest.mark.parametrize("period", ["30m", "6h", "24h", "7d"])
def test_the_same_sums_as_on_groqs_own_page(world, period):
    found = metrics(replay_groqs_six(world).browser, period=period)
    assert total(found["statuses"]) == total(found["models"]) == 6
    assert {row["status"] for row in found["statuses"]} == {200}
    assert total(found["models"], "input_tokens") == 618
    assert total(found["models"], "output_tokens") == 264


@pytest.mark.parametrize(
    ("period", "length"),
    [
        ("30m", timedelta(minutes=30)),
        ("6h", timedelta(hours=6)),
        ("24h", timedelta(days=1)),
        ("7d", timedelta(days=7)),
    ],
)
def test_each_call_is_in_its_step(world, period, length):
    browser = somebody_new(world)
    found = metrics(browser, period=period)
    assert (found["statuses"], found["models"]) == ([], [])
    steps = [datetime.fromisoformat(at) for at in found["steps"]]
    step = timedelta(seconds=found["step_seconds"])
    assert len(steps) * step == length
    assert {later - at for at, later in zip(steps, steps[1:], strict=False)} == {step}
    assert steps[-1] <= datetime.now(UTC)

    # The middle, because the page moves on when a step ends while this test runs.
    middle, tiny = steps[len(steps) // 2], timedelta(microseconds=1)
    add_calls(
        world,
        browser,
        ("app", "openai", "a", 200, 1, 10, middle - tiny),
        ("app", "openai", "a", 200, 1, 20, middle),
        ("app", "openai", "a", 200, 1, 30, middle + step - tiny),
        ("app", "openai", "a", 200, 1, 40, steps[0] - tiny),  # too old
    )
    calls = {
        datetime.fromisoformat(row["at"]): row["calls"]
        for row in metrics(browser, period=period)["models"]
    }
    assert calls == {middle - step: 1, middle: 2}


def test_filters_agree_with_the_list_of_calls(world):
    browser, now = somebody_new(world), datetime.now(UTC)
    apps = add_calls(
        world,
        browser,
        ("shop", "openai", "a", 200, 100, 7, now),
        ("shop", "openai", "a", 502, 100, 7, now),
        ("chat", "groq", "org/b", 429, 100, 7, now),
        ("chat", None, None, 404, 1, 0, now),
        ("chat", "openai", "a", None, None, 9, now),  # nobody finished it
        ("chat", "openai", "a", None, None, None, now),  # running
    )
    for asked in ({}, {"app": apps["shop"]}, {"model": "openai/a"}, {"model": "groq/org/b"}):
        found, listed = metrics(browser, **asked), logs(browser, **asked)["calls"]
        assert total(found["statuses"]) == len(listed), asked
        assert total(found["models"]) == len([call for call in listed if call["model"]]), asked
        running = [call for call in listed if call["status"] is None and not call["failed"]]
        assert total([row for row in found["statuses"] if row["running"]]) == len(running), asked


def test_somebody_else_sees_nothing_of_it(world):
    ann, ben, now = somebody_new(world), somebody_new(world), datetime.now(UTC)
    apps = add_calls(world, ben, ("secret app", "openai", "planted", 200, 1, 1, now))
    for asked in ({}, {"app": apps["secret app"]}, {"model": "openai/planted"}):
        found = metrics(ann, **asked)
        assert (found["statuses"], found["models"]) == ([], []), asked


@pytest.mark.parametrize("wrong", [{"period": "sk-secret"}, {"app": "sk-secret"}])
def test_a_wrong_filter_is_refused_without_repeating_it(world, wrong):
    answer = somebody_new(world).get("/metrics", params=wrong)
    assert (answer.status_code, "sk-secret" in answer.text) == (422, False)
