"""From OpenAI's format to Gemini's. The judge is what the real Gemini accepted."""

import json

import pytest

from backend.gateway.errors import Refusal
from backend.gateway.gemini import NO_SIGNATURE, to_gemini
from backend.gateway.request import ChatRequest, read_request
from backend.tests.record_gemini import PERSON, files_of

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


@pytest.mark.parametrize(
    ("name", "more"),
    [
        ("plain", {}),
        ("stream_other_languages", {}),
        ("one_tool", {"tools": [WEATHER]}),
        ("two_tools_stream", {"tools": [WEATHER]}),
        ("cut_off_stream", {"max_tokens": 60}),
        ("thinking_stream", {"reasoning_effort": "low"}),
        ("stop_word", {"stop": ["five"]}),
        ("json", {"response_format": PERSON_FORMAT}),
    ],
)
def test_we_send_what_the_real_gemini_accepted(name, more):
    messages = [{"role": "user", "content": words(name)}]
    if name == "plain":
        messages.insert(0, {"role": "system", "content": "Answer in one short sentence."})
    usual = {"messages": messages, "max_tokens": 2000, "reasoning_effort": "minimal"}
    expected = recorded(name)
    # We do not ask for the thoughts. Google bills them, but OpenAI's format has no place for them.
    expected["generationConfig"]["thinkingConfig"].pop("includeThoughts", None)

    found = sent(**usual | more)

    assert found.pop("cacheControl") == {"mode": "OFF"}  # newer than the recordings
    assert found == expected


def test_a_tool_conversation_is_the_one_that_the_real_gemini_accepted():
    accepted = recorded("tool_result")
    said = accepted["contents"][1]["parts"][0]
    call = step(said["functionCall"]["id"], **signed(said["thoughtSignature"]))
    text = json.dumps({"temperature_celsius": 18})
    user = {"role": "user", "content": words("tool_result")}
    messages = [user, {"role": "assistant", "tool_calls": [call]}, result(call["id"], text)]

    found = sent(messages=messages, tools=[WEATHER])["contents"]

    # The app gives a text, which we do not take apart. The command gave an object.
    theirs = accepted["contents"][2]["parts"][0]["functionResponse"]
    theirs["response"] = {"result": text}
    assert found == accepted["contents"]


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
