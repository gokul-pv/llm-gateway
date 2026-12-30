"""The list of calls, compared with a provider's own list and with the database.

On 2026-12-30 the owner sent six calls to Groq and recorded the answers. Groq's own page then showed
six rows with these tokens. The same answers, replayed through the gateway, must give the same rows.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from backend.tests.customer import add_customer, query
from backend.tests.test_failover import User, every_provider
from backend.tests.test_provider_keys import Both, somebody_new
from backend.tests.test_usage import add_calls, usage

# In the order in which they were sent. Input and output tokens as Groq's page showed them.
ON_GROQS_PAGE = {
    "plain": (83, 23),
    "stream_other_languages": (87, 68),
    "one_tool": (139, 30),
    "plain_second": (83, 22),
    "stream_other_languages_second": (87, 82),
    "one_tool_second": (139, 39),
}


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[Both]:
    with every_provider(postgres_server, app_user) as found:
        yield found


def logs(browser, **filters) -> dict:
    answer = browser.get("/logs", params=filters)
    assert answer.status_code == 200, answer.text
    return answer.json()


def replay_groqs_six(world: Both) -> User:
    add_customer(world.database, 1, tuple(f"recorded/{name}" for name in ON_GROQS_PAGE), "groq")
    user = User(world)
    for name in ON_GROQS_PAGE:
        answer = user.call(f"groq/recorded/{name}", stream="stream" in name)
        assert answer.status_code == 200, answer.text
    user.tries()  # waits until each has its cost
    return user


def test_the_same_rows_as_on_groqs_own_page(world):
    user = replay_groqs_six(world)
    found = logs(user.browser)
    newest_first = list(reversed(ON_GROQS_PAGE.items()))
    assert [
        (call["provider"], call["model"], (call["input_tokens"], call["output_tokens"]))
        for call in found["calls"]
    ] == [("groq", f"recorded/{name}", counted) for name, counted in newest_first]
    assert {(call["status"], call["failed"]) for call in found["calls"]} == {(200, False)}
    assert found["more"] is False
    for call in found["calls"]:
        assert 0 <= call["delay_ms"] <= call["total_ms"]


def test_the_same_sums_as_on_groqs_own_page(world):
    """Its page for the month showed 6 requests and 882 tokens, all on one day."""
    user = replay_groqs_six(world)
    found = usage(user.browser)
    sums = {"calls": 6, "errors": 0, "input_tokens": 618, "output_tokens": 264}
    assert found["total"].items() >= sums.items()
    for kind in ("days", "apps", "model_days"):
        for name, whole in sums.items():
            assert sum(row[name] for row in found[kind]) == whole, (kind, name)


def test_filters_agree_with_the_sums(world):
    browser, now = somebody_new(world), datetime.now(UTC)
    apps = add_calls(
        world,
        browser,
        ("shop", "openai", "a", 200, 100, 7, now),
        ("shop", "openai", "a", 502, 100, 7, now),
        ("chat", "groq", "org/b", 200, 100, 7, now),
        ("chat", None, None, 404, 1, 0, now),
        ("chat", "openai", "a", 499, 50, 9, now),  # the app left: not an error
        ("chat", "openai", "a", None, None, 9, now),  # nobody finished it
        ("chat", "openai", "a", None, None, None, now),  # running
    )
    sums = usage(browser)
    everything = logs(browser)["calls"]
    assert len(everything) == sums["total"]["calls"] == 7
    errors = logs(browser, errors=True)["calls"]
    assert len(errors) == sums["total"]["errors"] == 3
    assert all(call["failed"] for call in errors)
    assert [c["cost_nanos"] for c in everything if c["status"] is None and not c["failed"]] == [
        None
    ]
    for app in sums["apps"]:
        of_app = logs(browser, app=app["id"])["calls"]
        assert (len(of_app), {c["app"] for c in of_app}) == (app["calls"], {app["name"]})
    assert browser.get("/logs/models").json() == ["groq/org/b", "openai/a"]
    assert [c["model"] for c in logs(browser, model="groq/org/b")["calls"]] == ["org/b"]
    assert len(logs(browser, model="openai/a", app=apps["shop"], errors=True)["calls"]) == 1
    assert logs(browser, model="openai/unknown")["calls"] == []


def test_older_pages_have_each_call_once_also_with_equal_times(world):
    browser, now = somebody_new(world), datetime.now(UTC)
    # Three calls for each moment, so a page ends between calls of the same time.
    times = [now - timedelta(seconds=n // 3) for n in range(120)]
    add_calls(world, browser, *(("app", "openai", "a", 200, 1, 1, when) for when in times))
    seen: list[dict] = []
    page = logs(browser)
    sizes = [len(page["calls"])]
    seen += page["calls"]
    while page["more"]:
        page = logs(browser, before=seen[-1]["id"])
        sizes.append(len(page["calls"]))
        seen += page["calls"]
    assert sizes == [50, 50, 20]
    assert len({call["id"] for call in seen}) == 120
    assert [call["at"] for call in seen] == sorted((c["at"] for c in seen), reverse=True)


def test_a_backup_is_marked(world):
    user = User(world)
    user.choose("wandb/m", "groq/m")  # W&B is down in this world
    assert user.call("wandb/m").status_code == 200
    user.tries()
    calls = logs(user.browser)["calls"]
    assert [(c["provider"], c["failed"], c["backup"]) for c in calls] == [
        ("groq", False, True),
        ("wandb", True, False),
    ]


def test_ids_of_somebody_else_say_the_same_as_unknown_ids(world):
    """Ann must not learn that Ben has such a call or such an app."""
    ann, ben, now = somebody_new(world), somebody_new(world), datetime.now(UTC)
    apps = add_calls(world, ben, ("secret app", "openai", "planted", 200, 1, 1, now))
    add_calls(world, ann, ("mine", "openai", "a", 200, 1, 1, now))
    (his,) = logs(ben)["calls"]
    for name, his_id in (("before", his["id"]), ("app", apps["secret app"])):
        told = [ann.get("/logs", params={name: each}) for each in (his_id, str(uuid4()))]
        assert told[0].status_code == told[1].status_code == (404 if name == "before" else 200)
        assert told[0].content == told[1].content
    assert logs(ann, model="openai/planted")["calls"] == []
    assert ann.get("/logs/models").json() == ["openai/a"]


@pytest.mark.parametrize("wrong", [{"before": "sk-secret"}, {"app": "sk-secret"}, {"errors": "x"}])
def test_a_wrong_filter_is_refused_without_repeating_it(world, wrong):
    answer = somebody_new(world).get("/logs", params=wrong)
    assert (answer.status_code, "sk-secret" in answer.text) == (422, False)


def test_no_text_of_a_call_is_in_the_list(world):
    user = User(world)
    user.call("openai/m", [{"role": "user", "content": "planted-question"}])
    user.call("planted-name/of-a-model")
    user.tries()
    assert "planted" not in user.browser.get("/logs").text
    row = query(
        world.database, "SELECT count(*) AS n FROM calls WHERE workspace_id = $1", user.workspace
    )
    assert row["n"] == len(logs(user.browser)["calls"]) == 2
