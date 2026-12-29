"""What an app may send. OpenAI's own library is the list of what exists."""

import json
from collections.abc import Iterator
from typing import get_type_hints

import httpx2
import pytest
from openai.types.chat import completion_create_params as openai_params

from backend.gateway.errors import Refusal
from backend.gateway.providers import PROVIDERS
from backend.gateway.request import ChatRequest, read_request
from backend.tests.customer import OUTPUT_PRICE, budget
from backend.tests.test_first_call import HELLO, World, post, running
from experiments.common.processes import new_database
from experiments.security.case_2_request_read_twice.check import check

SCHEMA = {
    "type": "object",
    "properties": {"city": {"type": ["string", "null"], "enum": ["Köln", None], "default": None}},
}
WEATHER = {
    "type": "function",
    "function": {"name": "weather", "description": "d", "parameters": SCHEMA, "strict": True},
}
# A whole conversation with a tool, the way an app sends it back.
TALK: list = [
    {"role": "system", "content": "Be short."},
    {"role": "developer", "content": [{"type": "text", "text": "Use tools."}]},
    {"role": "user", "content": [{"type": "text", "text": "Weather?"}], "name": "ann"},
    {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "weather", "arguments": '{"city": "Köln"}'},
            }
        ],
    },
    {"role": "tool", "tool_call_id": "call_1", "content": "rain"},
    {"role": "assistant", "content": [{"type": "text", "text": "Rain."}]},
    {"role": "assistant", "content": [{"type": "refusal", "refusal": "No."}]},
    {"role": "user", "content": "Thanks"},
]
# Every field that is passed on unchanged, with a value that is not its default.
PASSED_ON: dict = {
    "messages": TALK,
    "frequency_penalty": -0.5,
    "logit_bias": {"50256": -100},
    "logprobs": True,
    "metadata": {"job": "nightly"},
    "parallel_tool_calls": False,
    "presence_penalty": 0.5,
    "prompt_cache_key": "k",
    "reasoning_effort": "low",
    "response_format": {
        "type": "json_schema",
        "json_schema": {"name": "answer", "schema": SCHEMA, "strict": True},
    },
    "safety_identifier": "a1",
    "seed": -7,
    "stop": ["\n", "END"],
    "store": False,
    "temperature": 0.2,
    "tool_choice": {"type": "function", "function": {"name": "weather"}},
    "tools": [WEATHER],
    "top_logprobs": 3,
    "top_p": 0.9,
    "user": "u1",
    "verbosity": "low",
}
# Fields the gateway reads itself.
HANDLED = {
    "model",
    "max_completion_tokens",
    "max_tokens",
    "n",
    "service_tier",
    "stream",
    "stream_options",
}
REFUSED: dict = {
    # These cost more than the tokens we reserve for.
    "audio": {"voice": "alloy", "format": "mp3"},
    "modalities": ["text", "audio"],
    "moderation": {"model": "omni-moderation-latest"},
    "prediction": {"type": "content", "content": "x"},
    "prompt_cache_options": {"mode": "implicit"},
    "prompt_cache_retention": "24h",
    "web_search_options": {},
    # Replaced by tools long ago.
    "function_call": "auto",
    "functions": [{"name": "f"}],
}


def ask(**change: object) -> ChatRequest:
    return read_request(json.dumps({"model": "openai/m", "messages": HELLO} | change).encode())


def for_openai(asked: ChatRequest) -> bytes:
    return PROVIDERS["openai"].request(asked, "m", None)


def refused(**change: object) -> dict:
    with pytest.raises(Refusal) as problem:
        ask(**change)
    assert problem.value.status == 400
    return problem.value.body["error"]


@pytest.fixture(scope="module")
def world(postgres_server) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database) as found:
        yield found


def test_every_field_of_openais_library_has_a_decision():
    """Fails when an update of the library brings a new field, so that somebody decides."""
    known = set(get_type_hints(openai_params.CompletionCreateParamsNonStreaming))
    assert known == set(PASSED_ON) | HANDLED | set(REFUSED)
    assert set(ChatRequest.model_fields) == set(PASSED_ON) | HANDLED


def test_the_provider_gets_exactly_what_the_app_sent(world):
    client = world.client(world.customer().gateway_key)
    client.chat.completions.create(model="openai/m", max_tokens=1000, n=1, **PASSED_ON)
    ours = {"model": "m", "max_completion_tokens": 1000, "service_tier": "default"}
    assert world.seen()[-1]["body"] == PASSED_ON | ours


def test_an_app_can_send_the_librarys_answer_back(world):
    """Apps append the answer as it is, with empty fields for things that did not happen."""
    client = world.client(world.customer().gateway_key)
    first = client.chat.completions.create(model="openai/full-message", messages=HELLO)
    message = first.choices[0].message
    assert message.annotations == []
    client.chat.completions.create(model="openai/m", messages=[*HELLO, message])
    sent = {"role": "assistant", "content": "hi", "refusal": None, "tool_calls": None}
    assert world.seen()[-1]["body"]["messages"][-1] == sent


@pytest.mark.parametrize("name", sorted(REFUSED))
def test_a_field_that_is_not_supported_is_named(name):
    error = refused(**{name: REFUSED[name]})
    assert error["param"] == name
    assert error["message"].startswith(f"{name}: ")


@pytest.mark.parametrize(
    ("change", "place"),
    [
        # Each of these can cost more than the reservation.
        ({"n": 2}, "n"),
        ({"service_tier": "priority"}, "service_tier"),
        ({"service_tier": "auto"}, "service_tier"),  # the project's setting can be "priority"
        ({"tools": [{"type": "web_search"}]}, "tools.0.type"),
        ({"tools": [{"type": "custom", "custom": {"name": "x"}}]}, "tools.0.type"),
        ({"tools": [WEATHER | {"price": 1}]}, "tools.0.price"),
        (
            {"messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {}}]}]},
            "messages.0.user.content.parts.0.type",
        ),
        (
            {"messages": [{"role": "assistant", "content": "x", "audio": {"id": "a"}}]},
            "messages.0.assistant.audio",
        ),
        # Mistakes that a provider would refuse too, but only after a reservation.
        ({"temperature": 2.1}, "temperature"),
        ({"temperature": "1"}, "temperature"),
        ({"top_p": -0.1}, "top_p"),
        ({"stop": ["a"] * 5}, "stop.list"),
        ({"stop": 5}, "stop.text"),
        ({"tools": []}, "tools"),
        ({"tool_choice": "always"}, "tool_choice.word"),
        ({"tool_choice": {"type": "allowed_tools"}}, "tool_choice.named.type"),
        ({"response_format": {"type": "xml"}}, "response_format"),
        ({"messages": [{"role": "robot", "content": "x"}]}, "messages.0"),
        ({"messages": [{"role": "user", "content": None}]}, "messages.0.user.content.text"),
        ({"messages": [{"role": "tool", "content": "x"}]}, "messages.0.tool.tool_call_id"),
        ({"messages": [{"role": "assistant"}]}, "messages.0.assistant"),
        ({"messages": [{"role": "user", "content": "x", "cost": 0}]}, "messages.0.user.cost"),
    ],
)
def test_a_wrong_value_is_refused_and_its_place_is_named(change, place):
    error = refused(**change)
    assert error["message"].startswith(f"{place}: "), error
    assert error["param"] == place.partition(".")[0]


@pytest.mark.filterwarnings("error")
def test_nothing_of_a_request_is_written_into_a_warning():
    """Pydantic warned about a named tool, and showed it. A warning ends up in the log."""
    for_openai(ask(**PASSED_ON))


def test_null_means_not_given():
    """OpenAI's library sends null when an app passes None."""
    nothing = dict.fromkeys((set(PASSED_ON) | HANDLED) - {"model", "messages"})
    assert for_openai(ask(**nothing)) == for_openai(ask())


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"[]",
        b"null",
        b"{",
        b"\xff\xfe",
        b'{"model": "openai/m", "messages": [{"role": "user", "content": "\\ud800"}]}',
        b'{"model": "openai/m", "messages": ' + b"[" * 100_000,
    ],
)
def test_what_is_not_proper_json_is_refused(body):
    with pytest.raises(Refusal) as problem:
        read_request(body)
    assert problem.value.status == 400


@pytest.mark.parametrize("value", ["NaN", "Infinity", "1e999", "1" * 5000, "[" * 150 + "]" * 150])
def test_strange_values_inside_a_schema_are_refused_or_sent_as_proper_json(value):
    def no_constants(name: str) -> None:
        raise AssertionError(f"{name} is not JSON")

    function = f'{{"name": "f", "parameters": {{"x": {value}}}}}'
    body = f'{{"model": "openai/m", "messages": {json.dumps(HELLO)}, '
    body += f'"tools": [{{"type": "function", "function": {function}}}]}}'
    try:
        sent = for_openai(read_request(body.encode()))
    except Refusal as problem:
        assert problem.status == 400
    else:
        json.loads(sent, parse_constant=no_constants)


def test_tools_count_in_the_reservation(world):
    """Tools and schemas are input that the provider bills, like text."""
    long_tool = {"type": "function", "function": {"name": "f", "description": "d" * 10_000}}
    # Enough for the output and a short text, but not for 10,000 more bytes.
    cap = 100 * OUTPUT_PRICE // 1_000_000 + 5000 * 150
    body = {"model": "openai/m", "messages": HELLO, "max_tokens": 100}
    customer = world.customer(cap)
    assert post(world, customer.gateway_key, body | {"tools": [long_tool]}).status_code == 402
    assert budget(world.database, customer)["spent_nanos"] == 0
    assert post(world, customer.gateway_key, body).status_code == 200


class Product:
    """Lets the check of the incident-2 experiment attack the real gateway."""

    def __init__(self, world: World):
        self.world = world
        self.key = world.customer().gateway_key

    def handle(self, content_type: str, body: bytes) -> dict:
        # The experiment had a field "prompt"; here that is a list of messages.
        if body.startswith(b"{"):
            asked = json.loads(body)
            text = asked.pop("prompt")
            asked |= {
                "model": f"openai/{asked['model']}",
                "messages": [{"role": "user", "content": text}],
            }
            body = json.dumps(asked).encode()
        before = len(self.world.seen())
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": content_type}
        url = f"{self.world.url}/v1/chat/completions"
        answer = httpx2.post(url, headers=headers, content=body)
        if answer.status_code != 200:
            assert len(self.world.seen()) == before
            raise PermissionError(answer.text)
        sent = self.world.seen()[-1]["body"]
        known = {"model", "messages", "max_completion_tokens", "service_tier"}
        rest = {name: value for name, value in sent.items() if name not in known}
        return {"model": sent["model"], "prompt": sent["messages"][0]["content"]} | rest


def test_incident_2_cannot_happen_here(world):
    check(Product(world))


@pytest.mark.parametrize("kind", [None, "text/plain", "application/jsonp", "APPLICATION/JSON; x=1"])
def test_only_json_is_accepted(world, kind):
    headers = {"Authorization": f"Bearer {world.customer().gateway_key}"}
    if kind:
        headers["Content-Type"] = kind
    body = json.dumps({"model": "openai/m", "messages": HELLO}).encode()
    answer = httpx2.post(f"{world.url}/v1/chat/completions", headers=headers, content=body)
    assert answer.status_code == (200 if kind and kind.startswith("APPLICATION") else 415)


def test_a_field_written_twice_has_one_meaning(world):
    """What we check and reserve for is what we send, whichever of the two is taken."""
    customer = world.customer(cap=1_000_000)  # not enough for 100,000 tokens of output
    body = '{"model": "openai/m", "messages": [{"role": "user", "content": "x"}], '
    headers = {
        "Authorization": f"Bearer {customer.gateway_key}",
        "Content-Type": "application/json",
    }
    url = f"{world.url}/v1/chat/completions"
    for first, second in ((1, 100_000), (100_000, 1)):
        before = len(world.seen())
        twice = f'{body}"max_tokens": {first}, "max_tokens": {second}}}'
        answer = httpx2.post(url, headers=headers, content=twice.encode())
        if answer.status_code == 200:
            assert world.seen()[-1]["body"]["max_completion_tokens"] == 1
        else:
            assert answer.status_code == 402
            assert len(world.seen()) == before
