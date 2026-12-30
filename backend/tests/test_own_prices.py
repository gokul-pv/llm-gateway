"""A user enters a price for a model that we do not know, and the gateway holds the cap with it."""

from collections.abc import Iterator

import asyncpg
import httpx2
import pytest

from backend.gateway.providers import PROVIDERS
from backend.tests.customer import INPUT_PRICE, OUTPUT_PRICE, query
from backend.tests.test_gateway_keys import create
from backend.tests.test_login import Browser
from backend.tests.test_provider_keys import (
    FULL,
    OK,
    Both,
    both_programs,
    call,
    fresh_key,
    outcome,
    somebody_new,
)

NO_PRICE = (400, "model_without_price")
PRICE = {"provider": "openai", "input_nanos_per_million": 1000, "output_nanos_per_million": 10**9}


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[Both]:
    with both_programs(postgres_server, app_user) as found:
        yield found


@pytest.fixture
def user(world) -> Browser:
    return somebody_new(world)


def set_price(browser, model: str, **change) -> str:
    answer = browser.post("/own-prices", json=PRICE | {"model": model} | change)
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


def own(browser) -> dict[str, dict]:
    return {m["model"]: m for m in browser.get("/models").json() if m["own_price"]}


def actions(world: Both, price: str) -> list[str]:
    rows = world.fetch("SELECT action FROM audit_log WHERE subject_id = $1", price)
    return [row[0] for row in rows]


def names(world: Both, app: str) -> list[str]:
    headers = {"Authorization": f"Bearer {app}"}
    answer = httpx2.get(f"{world.gateway}/v1/models", headers=headers)
    return [model["id"] for model in answer.json()["data"]]


def test_the_cap_holds_with_the_users_own_price(world, user):
    app = create(user)["key"]
    fresh_key(user, cap_nanos=1_500_000)
    assert outcome(call(world, app, "new")) == NO_PRICE
    first = set_price(user, "new")
    # Both calls may write 1000 tokens, which cost a million nano-dollars with this price.
    assert outcome(call(world, app, "new")) == OK
    assert outcome(call(world, app, "new")) == FULL
    second = set_price(user, "new", output_nanos_per_million=1)
    assert outcome(call(world, app, "new")) == OK

    assert own(user)["new"] == {
        "provider": "openai",
        "model": "new",
        "source": None,
        "own_price": second,
        "prices": [
            {"above_tokens": 0, "input_nanos_per_million": 1000, "output_nanos_per_million": 1}
            | {"cached_nanos_per_million": None, "written_nanos_per_million": None}
        ],
    }
    assert user.post(f"/own-prices/{first}/remove").status_code == 404  # it no longer counts
    assert user.post(f"/own-prices/{second}/remove").status_code == 204
    assert user.post(f"/own-prices/{second}/remove").status_code == 404
    assert outcome(call(world, app, "new")) == NO_PRICE
    assert own(user) == {}
    assert actions(world, first) == ["own_price_set"]
    assert actions(world, second) == ["own_price_set", "own_price_removed"]


def test_an_app_finds_the_model_in_its_list(world, user):
    app = create(user)["key"]
    fresh_key(user)
    set_price(user, "listed")
    set_price(user, "without-key", provider="groq")

    assert names(world, app) == ["openai/listed", "openai/m"]


def test_a_model_without_a_price_is_shown_and_takes_a_price_of_the_user(user):
    model = PROVIDERS["nvidia"].without_price[0]

    def shown() -> list[dict]:
        found = [m for m in user.get("/models").json() if m["provider"] == "nvidia"]
        assert len(found) == len(PROVIDERS["nvidia"].without_price)
        return [m for m in found if m["model"] == model]

    empty: dict = {"prices": [], "source": None, "own_price": None}
    assert shown() == [{"provider": "nvidia", "model": model} | empty]
    price = set_price(user, model, provider="nvidia")
    (found,) = shown()
    assert (found["own_price"], len(found["prices"])) == (price, 1)


def test_our_price_wins(world, user):
    """Also if we learn it only later. A price of the user's that is too low would pass the cap."""
    answer = user.post("/own-prices", json=PRICE | {"model": "m"})
    assert (answer.status_code, answer.json()) == (
        409,
        {"detail": "The gateway already has a price for this model."},
    )
    app = create(user)["key"]
    fresh_key(user, cap_nanos=1_500_000)
    set_price(user, "learned", output_nanos_per_million=1)
    query(
        world.database,
        "INSERT INTO prices (provider, model, starts_on, above_tokens, source, "
        "input_nanos_per_million, output_nanos_per_million) "
        "VALUES ('openai', 'learned', '2026-01-01', 0, 'https://x', $1, $2)",
        INPUT_PRICE,
        2 * OUTPUT_PRICE,
    )
    try:
        assert outcome(call(world, app, "learned")) == FULL
        assert own(user) == {}
        known = [m for m in user.get("/models").json() if m["model"] == "learned"]
        assert [(m["source"], m["own_price"]) for m in known] == [("https://x", None)]
    finally:
        query(world.database, "DELETE FROM prices WHERE model = 'learned'")


@pytest.mark.parametrize(
    "change",
    [
        {"model": ""},
        {"model": "two words"},
        {"model": "x" * 181},
        {"model": "gpt-search"},  # a search costs extra
        # A key in the wrong field: it would be stored and shown.
        *({"model": key} for key in ("sk-proj-x", "sk-or-v1-x", "gsk_x", "nvapi-x", "AIzaSyX")),
        *({"model": key} for key in ("AQ.x", "wandb_v1_x", "0123456789abcdef" * 2 + "01234567")),
        {"provider": "other"},
        {"provider": "openrouter", "model": "a/b:online"},
        {"input_nanos_per_million": 0},  # a cap could never be reached
        {"output_nanos_per_million": 0},
        {"input_nanos_per_million": -1},
        {"input_nanos_per_million": 1.5},
        {"input_nanos_per_million": "1"},
        {"output_nanos_per_million": 10**13 + 1},
        {"workspace_id": "x"},
    ],
)
def test_a_price_that_we_cannot_use(user, change):
    answer = user.post("/own-prices", json=PRICE | {"model": "new"} | change)
    assert answer.status_code == 422, answer.text
    assert own(user) == {}


def test_the_programs_cannot_change_an_old_price(world, user):
    set_price(user, "kept")
    for attack in ("DELETE FROM own_prices", "UPDATE own_prices SET input_nanos_per_million = 1"):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            query(world.ours, attack)


def test_the_price_of_one_customer_does_not_count_for_another(world, user):
    app = create(user)["key"]
    fresh_key(user, cap_nanos=1_500_000)
    set_price(somebody_new(world), "shared", output_nanos_per_million=1)
    assert outcome(call(world, app, "shared")) == NO_PRICE
    assert "openai/shared" not in names(world, app)
    set_price(user, "shared", output_nanos_per_million=2 * OUTPUT_PRICE)
    assert outcome(call(world, app, "shared")) == FULL
