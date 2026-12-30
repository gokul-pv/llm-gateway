"""Real answers of the OpenAI-compatible providers, replayed through the gateway.

OpenAI's own library reads them. See recordings/README.md. Gemini has its own file.
"""

import json
import re
from collections.abc import Iterator

import openai
import pytest

from backend.tests.customer import INPUT_PRICE, OUTPUT_PRICE, Customer, add_customer
from backend.tests.openai_requests import Order
from backend.tests.record import SOURCES, files_of, go_on
from backend.tests.test_first_call import DOLLAR, HELLO, World, running
from experiments.common.processes import new_database

NAMES = [
    *("plain", "stream_other_languages", "one_tool", "error_410", "error_429"),
    *("tool_result", "two_tools_stream", "cut_off_stream", "settings", "unknown_model"),
    *("sent_large_schema", "sent_json_object", "one_tool_at_a_time"),
]
RECORDED = ["groq", "wandb", "nvidia", "openrouter"]
MODELS = {provider: SOURCES[provider].model for provider in RECORDED}


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database, app_user) as found:
        yield found


def customer_of(world: World, provider: str) -> Customer:
    models = tuple(f"recorded/{name}" for name in NAMES)
    return add_customer(world.database, DOLLAR, models, provider)


def ask(world: World, customer: Customer, provider: str, name: str, **more):
    return world.client(customer.gateway_key).chat.completions.create(
        model=f"{provider}/recorded/{name}", messages=HELLO, **more
    )


def cost(prompt: int, output: int) -> int:
    return (prompt * INPUT_PRICE + output * OUTPUT_PRICE) // 10**6


# What each provider counted. Its thinking tokens are part of the output.
@pytest.mark.parametrize(
    ("provider", "prompt", "output"),
    [("groq", 83, 23), ("wandb", 79, 22), ("nvidia", 28, 31), ("openrouter", 28, 74)],
)
def test_plain_text(world, provider, prompt, output):
    customer = customer_of(world, provider)
    answer = ask(world, customer, provider, "plain")
    choice = answer.choices[0]
    assert choice.message.content.startswith("A ripe banana is typically")
    assert choice.finish_reason == "stop"
    assert (answer.usage.prompt_tokens, answer.usage.completion_tokens) == (prompt, output)
    assert world.settled(customer) == cost(prompt, output)


@pytest.mark.parametrize(
    ("provider", "counts"),
    [("groq", (87, 68)), ("wandb", (83, 82)), ("nvidia", (33, 369)), ("openrouter", (33, 246))],
)
def test_a_stream_with_other_languages(world, provider, counts):
    customer = customer_of(world, provider)
    stream = ask(world, customer, provider, "stream_other_languages", stream=True)
    text = "".join(piece.choices[0].delta.content or "" for piece in stream)
    assert "Nebel" in text and "霧" in text and "🌫" in text
    assert "\ufffd" not in text  # no letter was cut in two
    assert world.settled(customer) == cost(*counts)


@pytest.mark.parametrize("provider", RECORDED)
def test_a_tool_call(world, provider):
    choice = ask(world, customer_of(world, provider), provider, "one_tool").choices[0]
    [call] = choice.message.tool_calls
    assert call.function.name == "get_weather"
    assert json.loads(call.function.arguments) == {"city": "Köln"}
    assert choice.finish_reason == "tool_calls"


@pytest.mark.parametrize("provider", RECORDED)
def test_the_answer_after_a_tool_result(world, provider):
    choice = ask(world, customer_of(world, provider), provider, "tool_result").choices[0]
    assert "18" in choice.message.content
    # The provider accepted its own message back, with the id of the call and our result.
    about = json.loads(files_of("tool_result", provider)[0].read_bytes())
    _, said, result = about["request"]["body"]["messages"]
    assert said["tool_calls"][0]["id"] == result["tool_call_id"]
    # Some models behind OpenRouter need their thoughts again.
    assert ("reasoning_details" in said) == (provider == "openrouter")


@pytest.mark.parametrize(
    ("provider", "counts"),
    [("groq", (144, 31)), ("wandb", (144, 35)), ("nvidia", (297, 78)), ("openrouter", (297, 155))],
)
def test_a_tool_call_in_a_stream(world, provider, counts):
    """We asked for two cities at once. Each model asked for the first one only."""
    customer = customer_of(world, provider)
    stream = ask(world, customer, provider, "two_tools_stream", stream=True)
    choices = [piece.choices[0] for piece in stream]
    parts = [part for choice in choices for part in choice.delta.tool_calls or []]
    assert {part.index for part in parts} == {0}
    # W&B Inference sends the arguments in nine pieces, OpenRouter in two, the others in one.
    assert json.loads("".join(part.function.arguments for part in parts)) == {"city": "Köln"}
    assert choices[-1].finish_reason == "tool_calls"
    assert world.settled(customer) == cost(*counts)


@pytest.mark.parametrize(
    ("provider", "prompt", "text"),
    [("groq", 79, "Snail"), ("wandb", 75, "snail"), ("nvidia", 25, ""), ("openrouter", 25, "")],
)
def test_an_answer_that_reaches_its_limit(world, provider, prompt, text):
    """Both models of NVIDIA used all 60 tokens to think. The app sees why the answer is empty."""
    customer = customer_of(world, provider)
    stream = ask(world, customer, provider, "cut_off_stream", stream=True)
    choices = [piece.choices[0] for piece in stream]
    said = "".join(choice.delta.content or "" for choice in choices)
    assert text in said and bool(said) == bool(text)
    assert choices[-1].finish_reason == "length"
    assert world.settled(customer) == cost(prompt, 60)


def test_a_stop_word(world):
    choice = ask(world, customer_of(world, "nvidia"), "nvidia", "settings").choices[0]
    assert choice.message.content.split() == ["one", "two", "three", "four"]


@pytest.mark.parametrize("provider", RECORDED)
def test_an_unknown_model(world, provider):
    """Groq answers like OpenAI, W&B without "error", NVIDIA with text, OpenRouter with 400."""
    expected = openai.BadRequestError if provider == "openrouter" else openai.NotFoundError
    with pytest.raises(expected) as problem:
        ask(world, customer_of(world, provider), provider, "unknown_model")
    assert "may not know this model" in problem.value.message


def test_a_field_that_no_seller_supports(world):
    """OpenRouter refuses it with 404, but it does know the model."""
    with pytest.raises(openai.NotFoundError) as problem:
        ask(world, customer_of(world, "openrouter"), "openrouter", "one_tool_at_a_time")
    assert "supports every field" in problem.value.message
    assert "may not know" not in problem.value.message


@pytest.mark.parametrize("provider", ["groq", "wandb", "openrouter"])
def test_an_answer_in_json(world, provider):
    choice = ask(world, customer_of(world, provider), provider, "sent_json_object").choices[0]
    assert json.loads(choice.message.content).keys() == {"name", "age"}


@pytest.mark.parametrize("provider", ["groq", "openrouter"])
def test_a_large_schema(world, provider):
    choice = ask(world, customer_of(world, provider), provider, "sent_large_schema").choices[0]
    Order.model_validate_json(choice.message.content)


def test_an_answer_that_gets_stuck(world):
    """W&B Inference began with the right fields, then wrote blanks up to the limit. The app sees
    "length" and pays for all of it."""
    customer = customer_of(world, "wandb")
    choice = ask(world, customer, "wandb", "sent_large_schema").choices[0]
    assert choice.finish_reason == "length"
    assert world.settled(customer) == cost(82, 3000)


@pytest.mark.parametrize("provider", RECORDED)
def test_the_reservation_was_high_enough(provider):
    """Otherwise the spending cap would not hold."""
    for call in SOURCES[provider].calls:
        if call.follows:
            call = go_on(call, files_of(call.follows, provider)[1].read_bytes(), provider)
        for counted in re.findall(
            rb'"prompt_tokens":([0-9]+)', files_of(call.name, provider)[1].read_bytes()
        ):
            assert int(counted) <= call.limit, call.name


def test_a_model_that_nvidia_switched_off(world):
    with pytest.raises(openai.APIStatusError) as problem:
        ask(world, customer_of(world, "nvidia"), "nvidia", "error_410")
    assert problem.value.status_code == 410
    assert "may not know this model" in problem.value.message


def test_an_overloaded_seller_of_openrouter(world):
    customer = customer_of(world, "openrouter")
    with pytest.raises(openai.RateLimitError) as problem:
        ask(world, customer, "openrouter", "error_429")
    assert problem.value.response.headers["retry-after"] == "5"
    assert "Decart" not in problem.value.message  # never the provider's own words
    assert world.settled(customer) == 0  # OpenRouter does not bill it


@pytest.mark.parametrize("provider", RECORDED)
@pytest.mark.parametrize("name", ["plain", "stream_other_languages", "one_tool"])
def test_the_recording_is_what_we_asked_for(provider, name):
    about = json.loads(files_of(name, provider)[0].read_bytes())
    assert about["status"] == 200
    assert about["request"]["body"]["model"] == MODELS[provider]
