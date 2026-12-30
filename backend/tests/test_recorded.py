"""Real answers of the OpenAI-compatible providers, replayed through the gateway.

OpenAI's own library reads them. See recordings/README.md. Gemini has its own file.
"""

import json
from collections.abc import Iterator

import openai
import pytest

from backend.tests.customer import INPUT_PRICE, OUTPUT_PRICE, Customer, add_customer
from backend.tests.record import SOURCES, files_of
from backend.tests.test_first_call import DOLLAR, HELLO, World, running
from experiments.common.processes import new_database

NAMES = [
    *("plain", "stream_other_languages", "one_tool", "error_410", "error_429"),
    *("tool_result", "two_tools_stream", "cut_off_stream", "settings", "unknown_model"),
]
RECORDED = ["groq", "wandb", "nvidia"]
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
    ("provider", "prompt", "output"), [("groq", 83, 23), ("wandb", 79, 22), ("nvidia", 28, 31)]
)
def test_plain_text(world, provider, prompt, output):
    customer = customer_of(world, provider)
    answer = ask(world, customer, provider, "plain")
    choice = answer.choices[0]
    assert choice.message.content.startswith("A ripe banana is typically bright yellow")
    assert choice.finish_reason == "stop"
    assert (answer.usage.prompt_tokens, answer.usage.completion_tokens) == (prompt, output)
    assert world.settled(customer) == cost(prompt, output)


@pytest.mark.parametrize(
    ("provider", "counts"), [("groq", (87, 68)), ("wandb", (83, 82)), ("nvidia", (33, 369))]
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


def test_the_answer_after_a_tool_result(world):
    choice = ask(world, customer_of(world, "nvidia"), "nvidia", "tool_result").choices[0]
    assert "18°C" in choice.message.content
    # The provider accepted its own message back, with the id of the call and our result.
    about = json.loads(files_of("tool_result", "nvidia")[0].read_bytes())
    _, said, result = about["request"]["body"]["messages"]
    assert said["tool_calls"][0]["id"] == result["tool_call_id"]


def test_a_tool_call_in_a_stream(world):
    """We asked for two cities at once. The model decided to ask for one after the other."""
    customer = customer_of(world, "nvidia")
    stream = ask(world, customer, "nvidia", "two_tools_stream", stream=True)
    choices = [piece.choices[0] for piece in stream]
    [call] = [part for choice in choices for part in choice.delta.tool_calls or []]
    assert json.loads(call.function.arguments) == {"city": "Köln"}
    assert choices[-1].finish_reason == "tool_calls"
    assert world.settled(customer) == cost(297, 78)


def test_a_model_that_only_thinks_until_its_limit(world):
    """All 60 tokens went into its thoughts. The app sees why the answer is empty, and pays."""
    customer = customer_of(world, "nvidia")
    pieces = [p.choices[0] for p in ask(world, customer, "nvidia", "cut_off_stream", stream=True)]
    assert not "".join(piece.delta.content or "" for piece in pieces)
    assert pieces[-1].finish_reason == "length"
    assert world.settled(customer) == cost(25, 60)


def test_a_stop_word(world):
    choice = ask(world, customer_of(world, "nvidia"), "nvidia", "settings").choices[0]
    assert choice.message.content.split() == ["one", "two", "three", "four"]


def test_an_unknown_model_of_nvidia(world):
    """NVIDIA answers with plain text here, not with JSON."""
    with pytest.raises(openai.NotFoundError) as problem:
        ask(world, customer_of(world, "nvidia"), "nvidia", "unknown_model")
    assert "may not know this model" in problem.value.message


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
