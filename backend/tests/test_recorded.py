"""Real answers of the OpenAI-compatible providers, replayed through the gateway.

OpenAI's own library reads them. See recordings/README.md. Gemini has its own file.
"""

import json
from collections.abc import Iterator

import openai
import pytest

from backend.tests.customer import INPUT_PRICE, OUTPUT_PRICE, Customer, add_customer
from backend.tests.record import files_of
from backend.tests.test_first_call import DOLLAR, HELLO, World, running
from experiments.common.processes import new_database

NAMES = ("plain", "stream_other_languages", "one_tool", "error_410", "error_429")
RECORDED = ["groq", "wandb"]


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
@pytest.mark.parametrize(("provider", "output"), [("groq", 23), ("wandb", 22)])
def test_plain_text(world, provider, output):
    customer = customer_of(world, provider)
    answer = ask(world, customer, provider, "plain")
    choice = answer.choices[0]
    assert choice.message.content == "A ripe banana is typically bright yellow."
    assert choice.finish_reason == "stop"
    prompt = {"groq": 83, "wandb": 79}[provider]
    assert (answer.usage.prompt_tokens, answer.usage.completion_tokens) == (prompt, output)
    assert world.settled(customer) == cost(prompt, output)


@pytest.mark.parametrize(("provider", "counts"), [("groq", (87, 68)), ("wandb", (83, 82))])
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
    assert about["request"]["body"]["model"] == "openai/gpt-oss-20b"
