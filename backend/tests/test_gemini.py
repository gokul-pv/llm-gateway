"""Real answers of Gemini, replayed through the gateway and read by OpenAI's own library.

The model's name picks the recording. See recordings/README.md.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Iterator

import openai
import pytest
from openai.lib.streaming.chat import ChatCompletionStreamState
from openai.types.chat import ChatCompletion

from backend.gateway.providers import PROVIDERS
from backend.tests.customer import PROVIDER_KEY, Customer, add_customer, budget
from backend.tests.openai_requests import REQUESTS
from backend.tests.record import GEMINI, files_of
from backend.tests.test_first_call import DOLLAR, HELLO, World, running
from backend.tests.test_gemini_request import WEATHER, words
from experiments.common.processes import new_database

NAMES = tuple(call.name for call in GEMINI)
MODELS = (*NAMES, "error_503", "says")
INPUT, OUTPUT = 150, 750  # nano-dollars for one token


def about(name: str) -> dict:
    return json.loads(files_of(name)[0].read_bytes())


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database, app_user) as found:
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
    assert PROVIDERS["gemini"].address == "https://generativelanguage.googleapis.com/v1"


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


@pytest.mark.parametrize("name", REQUESTS)
def test_our_own_requests_and_their_real_answers(world, customer, name):
    """The answers to requests that the gateway itself translated."""
    counts = json.loads(files_of(name)[1].read_bytes())["usageMetadata"]
    more = {k: v for k, v in REQUESTS[name].items() if k != "model"}
    answer = ask(world, customer, name, **more)
    prompt = counts["promptTokenCount"]
    assert tokens(answer) == (prompt, counts["totalTokenCount"] - prompt, counts["totalTokenCount"])
    assert world.settled(customer) == cost(prompt, counts["totalTokenCount"] - prompt)
    called = name == "sent_many_tools"
    assert answer.choices[0].finish_reason == ("tool_calls" if called else "stop")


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
        ("unknown_model", False, openai.NotFoundError),
    ],
)
def test_a_recorded_error(world, customer, name, stream, exception):
    with pytest.raises(exception) as problem:
        world.client(customer.gateway_key).chat.completions.create(
            model=f"gemini/{name}", messages=HELLO, stream=stream
        )
    assert "thought_signature" not in str(problem.value)
    assert "gemini refused the call" in str(problem.value)
    assert ("may not know this model" in str(problem.value)) == (name == "unknown_model")
    assert "ListModels" not in str(problem.value)  # Google's own text
    assert world.settled(customer) == 0  # Google does not bill an answer with such a status


def test_json(world, customer):
    """The text comes in two parts, which only together are JSON."""
    answer = ask(world, customer, "json")
    text = answer.choices[0].message.content or ""
    assert json.loads(text) == {"name": "Elara Moonwhisper", "age": 124}


def test_a_stop_word(world, customer):
    choice = ask(world, customer, "stop_word").choices[0]
    assert (choice.message.content, choice.finish_reason) == ("one\ntwo\nthree\nfour\n", "stop")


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


def test_a_repeated_part_cannot_break_the_cap(world):
    """The first rule reserved 4,583 tokens for this call. The real Gemini counted 4,728."""
    name = "sent_repeated_schema"
    asked: dict = REQUESTS[name] | {"model": f"gemini/{name}"}
    # Enough for the first rule, but not for the real cost.
    customer = add_customer(world.database, cost(4_600, 3000), MODELS, "gemini")
    before = len(world.seen())
    with pytest.raises(openai.APIStatusError) as problem:
        world.client(customer.gateway_key).chat.completions.create(**asked)
    assert problem.value.code == "spending_cap_reached"
    assert len(world.seen()) == before
    assert budget(world.database, customer)["spent_nanos"] == 0


def test_a_schema_that_refers_to_itself_costs_nothing(world, customer):
    schema = {"$ref": "#/$defs/a", "$defs": {"a": {"items": {"$ref": "#/$defs/a"}}}}
    form = {"type": "json_schema", "json_schema": {"name": "a", "schema": schema}}
    before = len(world.seen())
    with pytest.raises(openai.BadRequestError, match="refers to itself"):
        ask(world, customer, "plain", response_format=form)
    assert len(world.seen()) == before
    assert budget(world.database, customer)["spent_nanos"] == 0


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("broken", [{"error": {"message": PROVIDER_KEY}}, {"candidates": 5}])
def test_an_error_inside_a_successful_answer(world, customer, stream, broken):
    with pytest.raises(openai.APIError) as problem:
        says(world, customer, broken, stream=stream)
    assert problem.value.code == "provider_failed"
    assert PROVIDER_KEY not in str(problem.value)
    assert world.settled(customer) > cost(0, 4096)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("candidate", [{}, {"content": {"role": "model"}}])
def test_a_limit_that_thinking_used_up_is_not_an_error(world, customer, candidate, stream):
    """Even at the level "minimal", the real Gemini thought for 75 tokens before one sentence."""
    counts = {"promptTokenCount": 46, "thoughtsTokenCount": 20, "totalTokenCount": 66}
    cut_off = {"candidates": [candidate | {"finishReason": "MAX_TOKENS"}], "usageMetadata": counts}
    found = says(world, customer, cut_off, stream=stream)
    if stream:
        reasons = [c.choices[0].finish_reason for c in found if c.choices]
        assert reasons[-1] == "length"
    else:
        choice = found.choices[0]
        assert (choice.message.content, choice.finish_reason) == ("", "length")
    assert world.settled(customer) == cost(46, 20)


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


def test_a_stream_starts_only_when_gemini_answers():
    """The first piece ends the measured delay, so it must not come before Gemini's own."""

    async def run() -> None:
        answered = False

        async def events() -> AsyncIterator[bytes]:
            nonlocal answered
            await asyncio.sleep(0)
            answered = True
            yield b'{"candidates": [{"content": {"parts": [{"text": "hi"}]}}]}'

        first = await anext(PROVIDERS["gemini"].events(events(), "m"))
        assert answered
        assert json.loads(first)["choices"][0]["delta"]["role"] == "assistant"

    asyncio.run(run())
