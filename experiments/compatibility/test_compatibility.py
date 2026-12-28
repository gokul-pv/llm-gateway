"""Can the unmodified OpenAI library read translated Anthropic and Gemini streams?"""

import hashlib
import json
import urllib.request

import anthropic.types
import jsonschema
import openai
import pydantic
import pytest
from google.genai import types as gemini_types
from openai.lib.streaming.chat import ChatCompletionStreamState

from experiments.common.processes import ROOT, running_app
from experiments.compatibility.server import TRANSLATORS, read_events
from experiments.compatibility.translate import (
    ProviderStreamError,
    from_anthropic,
    from_gemini,
)

PROVIDERS = ["anthropic", "gemini"]

DEFINITION_URL = (
    "https://raw.githubusercontent.com/openai/openai-openapi/"
    "62d7cac5fbb5ed2cc44ebe113812ed4b490a18a4/openapi.json"
)
DEFINITION_SHA256 = "b615d725c7c9044243f884e3a50c02b34f724b9b956e7e84d447df5f403ea1a3"


@pytest.fixture(scope="module")
def client():
    with running_app("experiments.compatibility.server:app") as url:
        yield openai.OpenAI(base_url=f"{url}/v1", api_key="fake", max_retries=0)


def ask(client: openai.OpenAI, model: str):
    return client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "Weather?"}],
        stream=True,
        stream_options={"include_usage": True},
    )


@pytest.mark.parametrize("provider", PROVIDERS)
def test_openai_library_reads_the_stream(client, provider):
    state = ChatCompletionStreamState()
    for chunk in ask(client, provider):
        state.handle_chunk(chunk)
    answer = state.get_final_completion()

    message = answer.choices[0].message
    assert message.content == "Checking Köln ☔"
    assert "private reasoning" not in answer.model_dump_json()
    calls = message.tool_calls or []
    assert [json.loads(c.function.arguments) for c in calls] == [{"city": "Köln"}, {"city": "Bonn"}]
    assert {c.function.name for c in calls} == {"get_weather"}
    assert len({c.id for c in calls}) == 2
    assert answer.choices[0].finish_reason == "tool_calls"
    assert answer.usage is not None
    assert (answer.usage.prompt_tokens, answer.usage.completion_tokens) == (100, 55)
    details = answer.usage.prompt_tokens_details
    assert details is not None and details.cached_tokens == 60


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_cut_off_answer_is_an_error(client, provider):
    with pytest.raises(openai.APIError, match="before the answer was complete"):
        list(ask(client, f"{provider}-cut-short"))


def test_provider_error_in_the_middle():
    start = read_events("anthropic")[:3]
    error = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    with pytest.raises(ProviderStreamError, match="Overloaded"):
        list(from_anthropic([*start, error], "m"))
    with pytest.raises(ProviderStreamError, match="busy"):
        list(from_gemini([{"error": {"code": 503, "message": "busy"}}], "m"))


def test_unknown_event_types_are_skipped():
    events = [{"type": "something_new"}, *read_events("anthropic")]
    assert len(list(from_anthropic(events, "m"))) == len(
        list(from_anthropic(read_events("anthropic"), "m"))
    )


def test_examples_match_the_providers_own_types():
    checker = pydantic.TypeAdapter(anthropic.types.RawMessageStreamEvent)
    for event in read_events("anthropic"):
        if event["type"] != "ping":  # the library handles pings before this step
            checker.validate_python(event)
    for event in read_events("gemini"):
        gemini_types.GenerateContentResponse.model_validate(event)


@pytest.fixture(scope="module")
def published_definition() -> dict:
    """OpenAI's own API definition: one fixed commit, checked by its hash."""
    file = ROOT / ".cache" / "openai-openapi.json"
    if not file.exists():
        file.parent.mkdir(exist_ok=True)
        with urllib.request.urlopen(DEFINITION_URL, timeout=60) as response:  # noqa: S310
            file.write_bytes(response.read())
    data = file.read_bytes()
    assert hashlib.sha256(data).hexdigest() == DEFINITION_SHA256, f"delete {file} and try again"
    return json.loads(data)


def definition_errors(definition: dict, chunk: dict) -> list[str]:
    schema = {
        "$ref": "#/components/schemas/CreateChatCompletionStreamResponse",
        "components": definition["components"],
    }
    return [e.message for e in jsonschema.Draft202012Validator(schema).iter_errors(chunk)]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_chunks_match_openais_published_definition(published_definition, provider):
    for chunk in TRANSLATORS[provider](read_events(provider), "m"):
        assert definition_errors(published_definition, chunk) == [], chunk


def test_the_definition_check_can_fail(published_definition):
    chunk = next(iter(from_gemini(read_events("gemini"), "m")))
    assert definition_errors(published_definition, chunk | {"object": "wrong"})
    del chunk["choices"]
    assert definition_errors(published_definition, chunk)
