"""Prices: what a call costs, which price counts today, and the file they come from."""

import asyncio
import json
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from itertools import groupby

import asyncpg
import pytest
from alembic import command

from backend.gateway.ledger import Price, Rates
from backend.gateway.providers import PROVIDERS
from backend.migrations.openrouter_prices import changed, lines_for, write
from backend.migrations.prices import FILE, load_prices, read_prices
from backend.migrations.run import config
from backend.tests.customer import INPUT_PRICE, OUTPUT_PRICE, Customer, query
from backend.tests.database import prepare
from backend.tests.test_calls import answer_with, record, says
from backend.tests.test_first_call import World, post, running
from experiments.common.processes import new_database

DOLLAR = 10**9
TODAY = date(2026, 12, 29)
# Dollars for a million tokens, so 100 tokens for one dollar cost 100_000 nano-dollars.
PLAIN = Price((Rates(1 * DOLLAR, 5 * DOLLAR),))
FULL = Price(
    (
        Rates(100 * DOLLAR, 500 * DOLLAR, 10 * DOLLAR, 125 * DOLLAR),
        Rates(200 * DOLLAR, 750 * DOLLAR, 20 * DOLLAR, 250 * DOLLAR, above=1000),
    )
)


@pytest.mark.parametrize(
    ("price", "tokens", "dollars_for_a_million"),
    [
        (PLAIN, (100, 10), 100 * 1 + 10 * 5),
        (PLAIN, (100, 10, 40, 60), 100 * 1 + 10 * 5),  # no other price for these parts
        (FULL, (100, 10, 40, 50), 10 * 100 + 40 * 10 + 50 * 125 + 10 * 500),
        (FULL, (100, 10, 40, 0), 60 * 100 + 40 * 10 + 10 * 500),
        # The provider did not say what it wrote, so it can be all that it did not read.
        (FULL, (100, 10, 40), 60 * 125 + 40 * 10 + 10 * 500),
        # More parts than the whole cannot be right.
        (FULL, (100, 10, 60, 50), 100 * 125 + 10 * 500),
        (FULL, (100, 10, 101, 0), 100 * 125 + 10 * 500),
        # Above the limit, the higher price counts for every token and not only for the rest.
        (FULL, (1000, 10, 0, 0), 1000 * 100 + 10 * 500),
        (FULL, (1001, 10, 1, 0), 1000 * 200 + 20 + 10 * 750),
        (FULL, (0, 0, 0, 0), 0),
    ],
)
def test_what_a_call_costs(price, tokens, dollars_for_a_million):
    assert price.cost(*tokens) == dollars_for_a_million * 1000


def test_a_reservation_covers_every_way_to_be_billed():
    for most_input in (0, 1, 999, 1000, 1001, 5000):
        most = FULL.most(most_input, 10)
        for used in {0, most_input // 2, min(1000, most_input), most_input}:
            for cached in {0, used // 3, used}:
                for written in (None, 0, used - cached, used):
                    assert FULL.cost(used, 10, cached, written) <= most


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database, app_user) as found:
        yield found


def set_price(world: World, model: str, starts_on: date, *rates: int | None, above: int = 0):
    query(
        world.database,
        "INSERT INTO prices (provider, model, starts_on, above_tokens, source, "
        "input_nanos_per_million, output_nanos_per_million, cached_nanos_per_million, "
        "written_nanos_per_million) VALUES ('openai', $1, $2, $3, 'test', $4, $5, $6, $7)",
        model,
        starts_on,
        above,
        *(*rates, None, None)[:4],
    )


def charged(world: World, customer: Customer, body: dict) -> dict:
    assert post(world, customer.gateway_key, body).status_code == 200
    return record(world, customer)


@pytest.mark.parametrize("stream", [False, True])
def test_cached_written_and_long_input_have_their_own_price(world, stream):
    customer = world.customer(cap=100 * DOLLAR)
    today = datetime.now(UTC).date()
    if not stream:  # the second run finds them
        for step in reversed(FULL.steps):  # the order in the table says nothing
            set_price(world, "says", today, *step[:4], above=step.above)
    usage = {"prompt_tokens": 2000, "completion_tokens": 10} | {
        "prompt_tokens_details": {"cached_tokens": 500, "cache_write_tokens": 300}
    }
    body = says(200, answer_with(usage))
    if stream:
        events = f"data: {json.dumps(answer_with(usage))}\n\ndata: [DONE]\n\n"
        text = json.dumps({"status": 200, "body": events})
        body |= {"messages": [{"role": "user", "content": text}], "stream": True}
    found = charged(world, customer, body)
    assert found["charged_nanos"] == FULL.cost(2000, 10, 500, 300)


def test_the_reservation_uses_the_price_for_long_input_only_if_the_input_can_be_long(world):
    customer = world.customer(cap=100 * DOLLAR)
    today = datetime.now(UTC).date()
    for step in FULL.steps:
        set_price(world, "m", today, *step[:4], above=step.above)
    try:
        for text, step in (("x", FULL.steps[0]), ("x" * 1000, FULL.steps[1])):
            body = {"messages": [{"role": "user", "content": text}], "max_tokens": 1}
            assert post(world, customer.gateway_key, {"model": "openai/m"} | body).is_success
            amount = query(
                world.database,
                "SELECT max(amount_nanos) AS most FROM calls WHERE workspace_id = $1",
                customer.workspace,
            )["most"]
            tokens = amount * 10**6 / (step.written or 0)
            assert len(text) < tokens < len(text) + 400
    finally:
        query(world.database, "DELETE FROM prices WHERE model = 'm' AND starts_on = $1", today)


def test_the_latest_price_that_has_begun_counts(world):
    customer = world.customer()
    today = datetime.now(UTC).date()
    usage = {"prompt_tokens": 100, "completion_tokens": 10}
    body = says(200, answer_with(usage))
    query(world.database, "DELETE FROM prices WHERE model = 'says'")
    set_price(world, "says", today - timedelta(days=9), 3 * INPUT_PRICE, 3 * OUTPUT_PRICE)
    set_price(world, "says", today + timedelta(days=1), 9 * INPUT_PRICE, 9 * OUTPUT_PRICE)
    old = Price((Rates(3 * INPUT_PRICE, 3 * OUTPUT_PRICE),)).cost(100, 10)
    assert charged(world, customer, body)["charged_nanos"] == old
    set_price(world, "says", today, 2 * INPUT_PRICE, 2 * OUTPUT_PRICE)
    assert post(world, customer.gateway_key, body).status_code == 200
    new = Price((Rates(2 * INPUT_PRICE, 2 * OUTPUT_PRICE),)).cost(100, 10)
    assert record(world, customer, count=2)["charged_nanos"] == new


def test_a_price_that_has_ended_is_no_price(world):
    customer = world.customer()
    today = datetime.now(UTC).date()
    set_price(world, "ended", today - timedelta(days=1), 1, 1)
    set_price(world, "ended", today, None, None)
    body = {"model": "openai/ended", "messages": [{"role": "user", "content": "x"}]}
    answer = post(world, customer.gateway_key, body)
    assert (answer.status_code, answer.json()["error"]["code"]) == (400, "model_without_price")


def test_a_price_that_has_not_begun_is_no_price(world):
    customer = world.customer()
    set_price(world, "later", datetime.now(UTC).date() + timedelta(days=1), 1, 1)
    body = {"model": "openai/later", "messages": [{"role": "user", "content": "x"}]}
    answer = post(world, customer.gateway_key, body)
    assert (answer.status_code, answer.json()["error"]["code"]) == (400, "model_without_price")


# The file.


def test_every_line_of_the_file_can_be_used():
    lines = list(read_prices())
    for (provider, model, starts_on), found in groupby(
        lines, key=lambda line: (line.provider, line.model, line.starts_on)
    ):
        steps = list(found)
        name = f"{provider}/{model}"
        assert provider in PROVIDERS
        assert re.fullmatch(r"[\x21-\x7e]{1,200}", name), name
        assert PROVIDERS[provider].only_tokens(model), f"a cap cannot limit {name}"
        above = [step.above_tokens for step in steps]
        assert above == sorted(set(above)) and above[0] == 0, f"{name} from {starts_on}"
        for step in steps:
            assert step.source.startswith("https://")
            if step.input is None:
                continue  # the price has ended
            assert step.cached is None or step.cached <= step.input, name
            assert step.written is None or step.written >= step.input, name
    keys = [(x.provider, x.model, x.starts_on, x.above_tokens) for x in lines]
    assert len(keys) == len(set(keys))
    # NVIDIA publishes no prices, so it works with a free key or with the user's own price.
    assert {line.provider for line in lines} == set(PROVIDERS) - {"nvidia"}


def test_a_change_that_is_already_announced_is_in_the_file():
    flash = [x for x in read_prices() if x.model == "gemini-3.8-flash"]
    assert [(x.starts_on, float(x.input or 0)) for x in flash] == [
        (date(2026, 12, 29), 0.75),
        (date(2027, 1, 1), 1.5),
    ]


def test_loading_the_file(database_url, tmp_path):
    command.upgrade(config(database_url), "head")
    count = len(list(read_prices()))
    for _ in range(2):
        assert asyncio.run(load_prices(database_url)) == count
    found = query(
        database_url,
        "SELECT count(*) AS n, (SELECT output_nanos_per_million FROM prices WHERE "
        "model = 'gpt-6-luna' AND above_tokens = 272000) AS long FROM prices",
    )
    assert found == {"n": count, "long": 750_000_000}

    # Somebody changed a line instead of adding one. Not even the lines before it are loaded.
    text = FILE.read_text().splitlines()
    new = text[1].replace("gemini,", "gemini,new-")
    other = tmp_path / "prices.csv"
    other.write_text("\n".join([text[0], new, text[1].replace(",0.1,", ",0.2,")]))
    with pytest.raises(ValueError, match="already has another price"):
        asyncio.run(load_prices(database_url, other))
    assert query(database_url, "SELECT count(*) AS n FROM prices") == {"n": count}


def test_the_programs_can_read_prices_and_not_change_them(database_url, app_user):
    ours = prepare(database_url, app_user)
    query(ours, "SELECT * FROM current_prices")
    for attack in ("INSERT INTO current_prices SELECT * FROM current_prices", "DELETE FROM prices"):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            query(ours, attack)


# OpenRouter's public list.


def offered(name: str = "a/b", output: str = "text", **price) -> dict:
    return {
        "id": name,
        "architecture": {"output_modalities": [output]},
        "pricing": {"prompt": "0.000001", "completion": "0.000002"} | price,
    }


LONG = {"min_prompt_tokens": 200, "prompt": "0.000003", "input_cache_write": "0.000004"}


def test_reading_a_model_of_openrouter():
    model = offered(input_cache_read="0.0000001", input_cache_write="0.00000125", overrides=[LONG])
    short, long = lines_for(model, TODAY)
    assert [float(x or 0) for x in (short.input, short.output, short.cached, short.written)] == [
        *(1, 2, 0.1, 1.25)
    ]
    # What a step does not mention stays as it was.
    assert [float(x or 0) for x in (long.input, long.output, long.cached, long.written)] == [
        *(3, 2, 0.1, 4)
    ]
    assert (short.above_tokens, long.above_tokens) == (0, 199)
    (fee,) = lines_for(offered(input_cache_write="0.0000001"), TODAY)
    assert float(fee.written or 0) == 1.1


@pytest.mark.parametrize(
    "model",
    [
        offered(output="image"),
        offered("~a/latest"),
        offered("a/b:online"),
        offered("perplexity/sonar"),
        offered(prompt="-1", completion="-1"),
        offered(request="0.1"),
        offered(internal_reasoning="0.000003"),
        offered(overrides=[{"utc_start": 100, "utc_end": 1500, "prompt": "0.000002"}]),
    ],
)
def test_a_model_with_other_costs_gets_no_price(model):
    assert list(lines_for(model, TODAY)) == []


def test_only_changed_prices_get_new_lines():
    first = changed([], [offered("a/b", overrides=[LONG]), offered("c/d")], TODAY)
    assert [line.model for line in first] == ["a/b", "a/b", "c/d"]
    later = TODAY + timedelta(days=30)
    now = [offered("a/b", overrides=[LONG]), offered("c/d", prompt="0.000009")]
    second = changed(first, now, later)
    assert [(line.model, line.starts_on, float(line.input or 0)) for line in second] == [
        ("c/d", later, 9)
    ]
    assert changed(first + second, now, later) == []
    # Once more on the same day, and the price has changed again: that has to wait for tomorrow.
    again = [now[0], offered("c/d", prompt="0.000008")]
    assert changed(first + second, again, later) == []
    third = changed(first + second, again, later + timedelta(days=1))
    assert [float(line.input or 0) for line in third] == [8]


def test_a_model_that_is_gone_or_costs_more_than_tokens_now_loses_its_price(database_url, tmp_path):
    first = changed([], [offered("a/b", overrides=[LONG]), offered("c/d"), offered("e/f")], TODAY)
    later = TODAY + timedelta(days=30)
    now = [offered("a/b", request="0.1"), offered("e/f")]
    ends = changed(first, now, later)
    assert [(x.model, x.starts_on, x.above_tokens, x.input, x.output) for x in ends] == [
        ("a/b", later, 0, None, None),
        ("c/d", later, 0, None, None),
    ]
    assert changed(first + ends, now, later + timedelta(days=1)) == []
    back = changed(first + ends, [offered("c/d"), offered("e/f")], later + timedelta(days=1))
    assert [x.model for x in back] == ["c/d"]
    # The file holds such a line, and the database takes it.
    file = tmp_path / "prices.csv"
    file.write_text(FILE.read_text().splitlines()[0] + "\n")
    write(ends, file)
    assert list(read_prices(file)) == ends
    command.upgrade(config(database_url), "head")
    assert asyncio.run(load_prices(database_url, file)) == 2


def test_half_a_price_is_refused(tmp_path):
    file = tmp_path / "prices.csv"
    head = FILE.read_text().splitlines()[0]
    file.write_text(f"{head}\nopenai,m,2026-01-01,0,1,,,,https://x,2026-01-01\n")
    with pytest.raises(ValueError, match="both input and output"):
        list(read_prices(file))
