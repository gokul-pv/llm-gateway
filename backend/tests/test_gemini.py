"""Real answers of Gemini, replayed through the gateway and read by OpenAI's own library.

The model's name picks the recording. See recordings/README.md.
"""

import json
from collections.abc import Iterator

import openai
import pytest
from openai.lib.streaming.chat import ChatCompletionStreamState
from openai.types.chat import ChatCompletion

from backend.gateway.providers import ADDRESSES, PROVIDERS
from backend.tests.customer import PROVIDER_KEY, Customer, add_customer, budget
from backend.tests.record_gemini import CALLS, files_of, is_recorded
from backend.tests.test_first_call import DOLLAR, HELLO, World, running
from backend.tests.test_gemini_request import WEATHER, words
from experiments.common.processes import new_database

NAMES = tuple(call.name for call in CALLS)
MODELS = (*NAMES, "error_503", "says")
INPUT, OUTPUT = 150, 750  # nano-dollars for one token


def missing(name: str):
    """The test runs as soon as the recording exists. Until then pytest shows it as "xfailed"."""
    reason = f"{name} is not recorded yet"
    return pytest.param(name, marks=pytest.mark.xfail(not is_recorded(name), reason=reason))


def about(name: str) -> dict:
    return json.loads(files_of(name)[0].read_bytes())


def answered() -> list[str]:
    return [name for name in NAMES if is_recorded(name) and about(name)["status"] == 200]


@pytest.fixture(scope="module")
def world(postgres_server) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database) as found:
        yield found


@pytest.fixture
def customer(world) -> Customer:
    return add_customer(world.database, DOLLAR, MODELS, "gemini")


def ask(world: World, customer: Customer, name: str, **more) -> ChatCompletion:
    asked: dict = {"model": f"gemini/{name}", "messages": HELLO} | more
    completions = world.client(customer.gateway_key).chat.completions
    if not name.endswith("_stream") and name != "stream_other_languages":
        return completions.create(**asked)
    state = ChatCompletionStreamState()
    chunks = completions.create(**asked, stream=True, stream_options={"include_usage": True})
    for chunk in chunks:
        state.handle_chunk(chunk)
    try:
        return state.get_final_completion()
    except openai.LengthFinishReasonError as cut_off:
        return cut_off.completion


def cost(prompt: int, output: int) -> int:
    return prompt * INPUT + output * OUTPUT


def tokens(answer: ChatCompletion) -> tuple[int, int, int]:
    assert answer.usage
    return answer.usage.prompt_tokens, answer.usage.completion_tokens, answer.usage.total_tokens


def test_the_address_is_googles():
    assert ADDRESSES["gemini"] == "https://generativelanguage.googleapis.com/v1"


def test_plain_text(world, customer):
    answer = ask(world, customer, "plain")
    choice = answer.choices[0]
    assert choice.message.content == "A ripe banana is yellow."
    assert (choice.finish_reason, choice.message.tool_calls) == ("stop", None)
    assert tokens(answer) == (52, 7, 59)
    assert world.settled(customer) == cost(52, 7)


def test_the_key_is_only_in_googles_header(world, customer):
    ask(world, customer, "plain")
    sent = world.seen()[-1]
    assert sent["address"] == "/gemini/v1/models/plain:generateContent?"
    assert sent["headers"]["x-goog-api-key"] == PROVIDER_KEY
    assert "authorization" not in sent["headers"]
    ask(world, customer, "thinking_stream")
    assert world.seen()[-1]["address"].endswith(":streamGenerateContent?alt=sse")


def test_a_stream_with_other_languages(world, customer):
    answer = ask(world, customer, "stream_other_languages")
    text = answer.choices[0].message.content or ""
    assert text.startswith("Dichter Nebel schleicht lautlos über das ruhige Meer")
    assert "灯台は迷える船を安全な港へと" in text and text.endswith("🌫️🌊🚨🚢✨")
    assert answer.choices[0].finish_reason == "stop"
    assert world.settled(customer) == cost(59, 153)


def test_a_whole_conversation_with_a_tool(world, customer):
    """The app only appends the library's message, as with OpenAI."""
    messages: list = [{"role": "user", "content": words("one_tool")}]
    first = ask(world, customer, "one_tool", messages=messages, tools=[WEATHER]).choices[0]
    assert first.finish_reason == "tool_calls"
    [call] = first.message.tool_calls or []
    assert call.type == "function"
    assert call.function.name == "get_weather"
    assert json.loads(call.function.arguments) == {"city": "Köln"}

    messages += [first.message, {"role": "tool", "tool_call_id": call.id, "content": "rain"}]
    last = ask(world, customer, "tool_result", messages=messages, tools=[WEATHER]).choices[0]

    assert last.message.content == "The weather in Köln is currently 18°C with light rain ☔."
    # The model's part is byte for byte the one that the real Gemini accepted.
    accepted = about("tool_result")["request"]["body"]["contents"]
    assert world.seen()[-1]["body"]["contents"][:2] == accepted[:2]
    assert world.settled(customer) == cost(96, 20) + cost(147, 18)


def test_two_tools_at_once_in_a_stream(world, customer):
    answer = ask(world, customer, "two_tools_stream", tools=[WEATHER])
    choice = answer.choices[0]
    assert choice.finish_reason == "tool_calls"
    calls: list = choice.message.tool_calls or []
    assert [json.loads(c.function.arguments)["city"] for c in calls] == ["Köln", "Bonn"]
    assert len({c.id for c in calls}) == 2
    assert world.settled(customer) == cost(103, 39)

    # Send back what the library put together from the stream.
    results = [{"role": "tool", "tool_call_id": c.id, "content": "rain"} for c in calls]
    messages: list = [*HELLO, choice.message, *results]
    ask(world, customer, "tool_result", messages=messages, tools=[WEATHER])
    first, second = world.seen()[-1]["body"]["contents"][1]["parts"]
    assert first["thoughtSignature"] in files_of("two_tools_stream")[1].read_text()
    assert "thoughtSignature" not in second


def test_a_cut_off_answer_says_so(world, customer):
    answer = ask(world, customer, "cut_off_stream", max_tokens=60)
    assert answer.choices[0].finish_reason == "length"
    assert (answer.choices[0].message.content or "").endswith("wake when the dew was thick")
    # Somebody could go on with the answer with this token, so the app does not get it.
    assert "ontinuation" not in answer.model_dump_json()
    assert world.settled(customer) == cost(48, 60)


def test_thinking_is_charged_as_output(world, customer):
    """Google counts thinking apart. Without it, this answer would look 39% cheaper."""
    answer = ask(world, customer, "thinking_stream", reasoning_effort="low")
    assert tokens(answer) == (66, 149 + 102, 317)
    assert answer.usage and answer.usage.completion_tokens_details
    assert answer.usage.completion_tokens_details.reasoning_tokens == 102
    assert world.settled(customer) == cost(66, 251)


@pytest.mark.parametrize(
    ("name", "stream", "exception"),
    [
        # An error of a streaming call says that it is a stream, but it is not.
        ("tool_result_without_signature", True, openai.BadRequestError),
        ("tool_result_without_signature", False, openai.BadRequestError),
        ("error_503", False, openai.InternalServerError),
        pytest.param(
            *("unknown_model", False, openai.NotFoundError),
            marks=pytest.mark.xfail(not is_recorded("unknown_model"), reason="not recorded yet"),
        ),
    ],
)
def test_a_recorded_error(world, customer, name, stream, exception):
    with pytest.raises(exception) as problem:
        world.client(customer.gateway_key).chat.completions.create(
            model=f"gemini/{name}", messages=HELLO, stream=stream
        )
    assert "thought_signature" not in str(problem.value)
    assert "gemini refused the call" in str(problem.value)
    assert world.settled(customer) > cost(0, 4096)  # in full, until task 3.4


@pytest.mark.parametrize("name", [missing("json")])
def test_json(world, customer, name):
    answer = ask(world, customer, name)
    assert json.loads(answer.choices[0].message.content or "").keys() == {"name", "age"}


@pytest.mark.parametrize("name", [missing("stop_word")])
def test_a_stop_word(world, customer, name):
    answer = ask(world, customer, name)
    text = answer.choices[0].message.content or ""
    assert "four" in text and "five" not in text
    assert answer.choices[0].finish_reason == "stop"


@pytest.mark.parametrize("name", answered())
def test_the_real_token_count_is_below_our_limit(world, customer, name):
    """The reservation counts each byte we send as one token. Google adds hidden tokens."""
    found = ask(world, customer, name).usage
    assert found
    asked = json.dumps(about(name)["request"]["body"], ensure_ascii=False).encode()
    assert found.prompt_tokens < len(asked)


# From here on: answers that Google's reference describes, but that we could not record.


def says(world: World, customer: Customer, *events: object, status: int = 200, stream=False):
    if stream:
        body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
    else:
        body = json.dumps(events[0])
    message = {"role": "user", "content": json.dumps({"status": status, "body": body})}
    asked: dict = {"model": "gemini/says", "messages": [message], "stream": stream}
    answer = world.client(customer.gateway_key).chat.completions.create(**asked)
    return list(answer) if stream else answer


def event(finish: str | None = None, *parts: dict, **counts: int) -> dict:
    found: dict = {"candidates": [{"content": {"parts": list(parts)}}]}
    if finish:
        found["candidates"][0]["finishReason"] = finish
    if counts:
        found["usageMetadata"] = counts
    return found


COUNTS = {"promptTokenCount": 10, "candidatesTokenCount": 5, "totalTokenCount": 15}


@pytest.mark.parametrize("finish", ["MALFORMED_FUNCTION_CALL", "OTHER", "NEW_REASON", None])
@pytest.mark.parametrize("stream", [False, True])
def test_an_answer_that_went_wrong_is_an_error(world, customer, finish, stream):
    """Not a filter and not a complete answer."""
    with pytest.raises(openai.APIError) as problem:
        says(world, customer, event(finish, {"text": "half"}, **COUNTS), stream=stream)
    assert problem.value.code == "provider_failed"
    spent = world.settled(customer)
    assert spent > cost(0, 4096) if stream else spent == cost(10, 5)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("broken", [{"error": {"message": PROVIDER_KEY}}, {"candidates": 5}])
def test_an_error_inside_a_successful_answer(world, customer, stream, broken):
    with pytest.raises(openai.APIError) as problem:
        says(world, customer, broken, stream=stream)
    assert problem.value.code == "provider_failed"
    assert PROVIDER_KEY not in str(problem.value)
    assert world.settled(customer) > cost(0, 4096)


def test_a_blocked_question_and_a_blocked_answer(world, customer):
    blocked = {"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": COUNTS}
    for answer in (blocked, event("SAFETY", **COUNTS)):
        assert says(world, customer, answer).choices[0].finish_reason == "content_filter"


def test_thoughts_are_not_shown_and_a_missing_id_is_made(world, customer):
    call = {"functionCall": {"name": "now"}}
    answer = says(world, customer, event("STOP", {"text": "hm", "thought": True}, call, call))
    message = answer.choices[0].message
    assert message.content is None
    first, second = message.tool_calls
    assert first.id != second.id
    assert first.function.arguments == "{}"


@pytest.mark.parametrize(
    ("counts", "spent"),
    [
        # Tokens of a tool's prompt are input.
        (COUNTS | {"toolUsePromptTokenCount": 7, "totalTokenCount": 22}, cost(17, 5)),
        # A kind of token that we do not know is output, the more expensive one.
        (COUNTS | {"totalTokenCount": 100}, cost(10, 90)),
    ],
)
def test_no_token_is_forgotten(world, customer, counts, spent):
    says(world, customer, event("STOP", {"text": "x"}, **counts))
    assert world.settled(customer) == spent


@pytest.mark.parametrize("counts", [{}, {"promptTokenCount": 1}, COUNTS | {"promptTokenCount": -9}])
@pytest.mark.parametrize("stream", [False, True])
def test_without_a_proper_count_the_call_is_charged_in_full(world, customer, counts, stream):
    says(world, customer, event("STOP", {"text": "x"}, **counts), stream=stream)
    assert world.settled(customer) > cost(0, 4096)


def test_a_wrong_provider_key(world, customer):
    """Google answers 400 for it. The app must not look for the mistake in its request."""
    details = [{"reason": "API_KEY_INVALID", "domain": "googleapis.com"}]
    error = {"code": 400, "message": PROVIDER_KEY, "status": "INVALID_ARGUMENT", "details": details}
    with pytest.raises(openai.APIStatusError) as problem:
        says(world, customer, {"error": error}, status=400)
    assert (problem.value.status_code, problem.value.code) == (424, "provider_key_rejected")
    assert PROVIDER_KEY not in str(problem.value)


def test_a_models_name_cannot_change_the_address():
    path = PROVIDERS["gemini"].path("../x?key=1#", stream=False)
    assert path == "/models/..%2Fx%3Fkey%3D1%23:generateContent"


def test_a_call_that_does_not_fit_under_the_cap_is_not_sent(world):
    customer = add_customer(world.database, cost(0, 4096), MODELS, "gemini")
    before = len(world.seen())
    with pytest.raises(openai.APIStatusError) as problem:
        ask(world, customer, "plain")
    assert problem.value.code == "spending_cap_reached"
    assert len(world.seen()) == before
    assert budget(world.database, customer)["spent_nanos"] == 0
