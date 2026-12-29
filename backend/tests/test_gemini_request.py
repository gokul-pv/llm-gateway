"""From OpenAI's format to Gemini's. The judge is what the real Gemini accepted."""

import json
import re

import pytest

from backend.gateway.errors import Refusal
from backend.gateway.gemini import NO_SIGNATURE, to_gemini
from backend.gateway.providers import PROVIDERS
from backend.gateway.request import ChatRequest, read_request
from backend.tests.record_gemini import CALLS, PERSON, files_of, is_recorded

SCHEMA = {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}
WEATHER = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Current weather in one city",
        "parameters": SCHEMA,
    },
}
PERSON_FORMAT = {"type": "json_schema", "json_schema": {"name": "person", "schema": PERSON}}
USER = {"role": "user", "content": "Hello"}


def ask(**fields: object) -> ChatRequest:
    body = {"model": "gemini/gemini-helium", "messages": [USER]} | fields
    return read_request(json.dumps(body).encode())


def sent(model: str = "gemini-helium", **fields: object) -> dict:
    return json.loads(to_gemini(ask(**fields), model))


def recorded(name: str) -> dict:
    """The request as the owner's command sent it."""
    return json.loads(files_of(name)[0].read_bytes())["request"]["body"]


def words(name: str) -> str:
    return recorded(name)["contents"][0]["parts"][0]["text"]


def step(call: str = "c1", **more: object) -> dict:
    function = {"name": "get_weather", "arguments": '{"city": "Köln"}'}
    return {"id": call, "type": "function", "function": function} | more


def signed(value: str) -> dict:
    return {"extra_content": {"google": {"thought_signature": value}}}


def result(call: str = "c1", content: object = "rain") -> dict:
    return {"role": "tool", "tool_call_id": call, "content": content}


def tool_result_again() -> dict:
    """The recorded conversation, as an app sends it."""
    said = recorded("tool_result")["contents"][1]["parts"][0]
    call = step(said["functionCall"]["id"], **signed(said["thoughtSignature"]))
    user = {"role": "user", "content": words("tool_result")}
    text = json.dumps({"temperature_celsius": 18})
    messages = [user, {"role": "assistant", "tool_calls": [call]}, result(call["id"], text)]
    return {"messages": messages, "tools": [WEATHER]}


# What an app sends for each recorded answer with status 200.
SHORT = [{"role": "system", "content": "Answer in one short sentence."}]
ASKED: dict[str, dict] = {
    "plain": {"messages": [*SHORT, {"role": "user", "content": words("plain")}]},
    "stream_other_languages": {},
    "one_tool": {"tools": [WEATHER]},
    "two_tools_stream": {"tools": [WEATHER]},
    "cut_off_stream": {"max_tokens": 60},
    "thinking_stream": {"reasoning_effort": "low"},
    "stop_word": {"stop": ["five"]},
    "json": {"response_format": PERSON_FORMAT},
    "tool_result": tool_result_again(),
}


def asked_again(name: str) -> ChatRequest:
    messages = [{"role": "user", "content": words(name)}]
    usual = {"messages": messages, "max_tokens": 2000, "reasoning_effort": "minimal"}
    return ask(**usual | ASKED[name])


@pytest.mark.parametrize("name", ASKED)
def test_we_send_what_the_real_gemini_accepted(name):
    expected = recorded(name)
    # We do not ask for the thoughts. Google bills them, but OpenAI's format has no place for them.
    expected["generationConfig"]["thinkingConfig"].pop("includeThoughts", None)
    if name == "tool_result":
        # The app gives a text, which we do not take apart. The command gave an object.
        answer = expected["contents"][2]["parts"][0]["functionResponse"]
        answer["response"] = {"result": json.dumps({"temperature_celsius": 18})}

    found = json.loads(to_gemini(asked_again(name), "gemini-helium"))

    assert found.pop("cacheControl") == {"mode": "OFF"}  # newer than the recordings
    assert found == expected


def real_input(name: str) -> int:
    """The tokens that Google counted."""
    return int(re.findall(r'"promptTokenCount": ([0-9]+)', files_of(name)[1].read_text())[-1])


def limit(asked: ChatRequest) -> int:
    return PROVIDERS["gemini"].most_input(asked, to_gemini(asked, "gemini-helium"))


def test_every_real_token_count_is_below_our_limit():
    """The cap depends on it. Only small schemas and one small tool were recorded."""
    answered = {
        c.name
        for c in CALLS
        if not c.limit and json.loads(files_of(c.name)[0].read_bytes())["status"] == 200
    }
    assert answered == set(ASKED)  # a new recording must be measured too
    for name in ASKED:
        assert real_input(name) * 2 < limit(asked_again(name)), name


@pytest.mark.parametrize(
    "call",
    [
        # Until the owner has recorded them, pytest shows them as "xfailed".
        pytest.param(
            call,
            id=call.name,
            marks=pytest.mark.xfail(
                not is_recorded(call.name), reason="not recorded yet", raises=FileNotFoundError
            ),
        )
        for call in CALLS
        if call.limit
    ],
)
def test_the_real_gemini_accepts_what_the_gateway_sends(call):
    about = json.loads(files_of(call.name)[0].read_bytes())
    assert about["request"]["body"] == call.body  # otherwise record it again
    assert about["status"] == 200
    assert real_input(call.name) <= call.limit


def test_the_limit_grows_faster_than_the_cost_of_a_schema():
    """Google adds hidden text for a schema. We assume the worst, that it grows with the schema."""
    size = len(json.dumps(PERSON))
    # Both questions are short and have no other settings. The rest of the count is the schema.
    tokens_per_byte = (real_input("json") - real_input("stop_word")) / size
    assert 1 < tokens_per_byte < 1.5  # so one token for each byte would not be enough

    def with_schema(fields: int) -> tuple[int, int]:
        schema = {"type": "object", "properties": {f"f{n}": PERSON for n in range(fields)}}
        form = {"type": "json_schema", "json_schema": {"name": "large", "schema": schema}}
        return len(json.dumps(schema)), limit(ask(response_format=form))

    small, small_limit = with_schema(1)
    large, large_limit = with_schema(200)
    assert large_limit - small_limit >= 2 * tokens_per_byte * (large - small)


def test_results_of_calls_at_the_same_time_stay_together():
    """Google refuses call, result, call, result."""
    two = {"role": "assistant", "content": "Both.", "tool_calls": [step(**signed("s")), step("c2")]}
    one = {"role": "assistant", "tool_calls": [step("c3", **signed("t"))]}
    parts = [{"type": "text", "text": "ra"}, {"type": "text", "text": "in"}]
    messages = [USER, two, result(), result("c2", parts), one, result("c3"), USER]

    contents = sent(messages=messages)["contents"]

    assert [c["role"] for c in contents] == ["user", "model", "user", "model", "user", "user"]
    text, first, second = contents[1]["parts"]
    assert text == {"text": "Both."}
    assert first["thoughtSignature"] == "s"
    assert "thoughtSignature" not in second
    answers = [part["functionResponse"] for part in contents[2]["parts"]]
    assert [a["id"] for a in answers] == ["c1", "c2"]
    assert [a["response"] for a in answers] == [{"result": "rain"}] * 2


def test_a_lost_signature_is_replaced_by_googles_word_for_it():
    """The first call of each step needs one, or Gemini refuses the whole conversation."""
    steps = [{"role": "assistant", "tool_calls": [step(), step("c2")]}, result(), result("c2")]
    found = sent(messages=[USER, *steps])["contents"][1]["parts"]
    assert [part.get("thoughtSignature") for part in found] == [NO_SIGNATURE, None]
    # Older models have no signature for some calls, so there it is not lost.
    older = sent("gemini-2.5-flash", messages=[USER, *steps])["contents"][1]["parts"]
    assert not any("thoughtSignature" in part for part in older)


def test_the_signature_is_not_sent_to_openai():
    call = step(index=0, **signed("s"))
    call["function"] |= {"parsed_arguments": None}
    asked = ask(messages=[USER, {"role": "assistant", "tool_calls": [call], "parsed": None}])
    message = json.loads(asked.for_provider("m"))["messages"][1]
    assert message == {"role": "assistant", "tool_calls": [step()]}


def test_settings():
    found = sent(
        temperature=0.2,
        top_p=0.9,
        seed=-7,
        presence_penalty=0.5,
        frequency_penalty=-0.5,
        stop="END",
        store=False,
        response_format={"type": "json_schema", "json_schema": {"name": "a", "schema": SCHEMA}},
    )
    assert found["generationConfig"] == {
        "maxOutputTokens": 4096,
        "temperature": 0.2,
        "topP": 0.9,
        "seed": -7,
        "presencePenalty": 0.5,
        "frequencyPenalty": -0.5,
        "stopSequences": ["END"],
        "responseMimeType": "application/json",
        "responseJsonSchema": SCHEMA,
    }
    assert found["store"] is False
    assert sent(stop=["a", "b"])["generationConfig"]["stopSequences"] == ["a", "b"]
    plain = sent(response_format={"type": "text"}, stop=None)
    assert plain["generationConfig"] == {"maxOutputTokens": 4096}
    json_only = sent(response_format={"type": "json_object"})["generationConfig"]
    assert json_only == {"maxOutputTokens": 4096, "responseMimeType": "application/json"}


@pytest.mark.parametrize(
    ("choice", "mode"),
    [
        ("none", {"mode": "NONE"}),
        ("auto", {"mode": "AUTO"}),
        ("required", {"mode": "ANY"}),
        (
            {"type": "function", "function": {"name": "get_weather"}},
            {"mode": "ANY", "allowedFunctionNames": ["get_weather"]},
        ),
    ],
)
def test_choosing_a_tool(choice, mode):
    bare = {"type": "function", "function": {"name": "now"}}
    found = sent(tools=[WEATHER, bare], tool_choice=choice)
    assert found["toolConfig"] == {"functionCallingConfig": mode}
    # Google requires a description.
    assert found["tools"][0]["functionDeclarations"][1] == {"name": "now", "description": "now"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("logit_bias", {"5": 1}),
        ("logprobs", True),
        ("top_logprobs", 3),
        ("verbosity", "low"),
        ("parallel_tool_calls", False),
        ("reasoning_effort", "none"),
        ("reasoning_effort", "max"),
        ("seed", 2**31),
        ("messages", [USER | {"name": "ann"}]),
        ("messages", [{"role": "system", "content": "Be short."}]),
        ("messages", [USER, result()]),
    ],
)
def test_what_gemini_cannot_do_is_refused_before_it_costs_anything(field, value):
    with pytest.raises(Refusal) as problem:
        sent(**{field: value})
    assert problem.value.status == 400
    assert problem.value.body["error"]["param"] == field


@pytest.mark.parametrize(
    "arguments", ["", "{", "[1]", '"x"', "null", "[" * 100_000, '{"a": NaN}', '{"a": 1e999}']
)
def test_broken_arguments_are_a_clear_error(arguments):
    call = step(function={"name": "f", "arguments": arguments})
    with pytest.raises(Refusal) as problem:
        sent(messages=[USER, {"role": "assistant", "tool_calls": [call]}])
    assert problem.value.status == 400


def test_every_field_is_translated_refused_or_known_to_be_dropped():
    """Fails when the request object gets a new field, so that somebody decides."""
    translated = {
        *("messages", "max_completion_tokens", "max_tokens", "temperature", "top_p", "seed"),
        *("presence_penalty", "frequency_penalty", "stop", "store", "response_format"),
        *("tools", "tool_choice", "reasoning_effort"),
    }
    refused = {"logit_bias", "logprobs", "top_logprobs", "verbosity", "parallel_tool_calls"}
    # They change nothing in the answer: labels, and hints for OpenAI's own cache.
    dropped = {"metadata", "prompt_cache_key", "safety_identifier", "user"}
    # The address, or what the gateway decides itself.
    ours = {"model", "n", "service_tier", "stream", "stream_options"}
    assert set(ChatRequest.model_fields) == translated | refused | dropped | ours
    labels: dict = {"metadata": {"a": "b"}, "prompt_cache_key": "k", "safety_identifier": "s"}
    assert sent(user="u", parallel_tool_calls=True, **labels) == sent()
