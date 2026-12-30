"""Every provider of the registry. A new entry is tested here without a new line."""

import json
import re
from collections.abc import Iterator

import pytest

from backend.gateway.errors import Refusal
from backend.gateway.ledger import Price, Rates
from backend.gateway.openai_compatible import OpenAICompatible
from backend.gateway.providers import PROVIDERS
from backend.gateway.request import ChatRequest, read_request
from backend.tests.customer import INPUT_PRICE, OUTPUT_PRICE, PROVIDER_KEY
from backend.tests.test_first_call import HELLO, REAL_COST, World, post, running
from backend.tests.test_request import HANDLED, PASSED_ON, TALK, WEATHER, ask
from experiments.common.processes import ROOT, new_database

SAME_FORMAT = [name for name, one in PROVIDERS.items() if isinstance(one, OpenAICompatible)]
PRICE = Price((Rates(INPUT_PRICE, OUTPUT_PRICE),))
GUIDE = ROOT / "docs" / "guides" / "providers.md"


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database, app_user) as found:
        yield found


def body_for(provider: str, asked: ChatRequest, price: Price | None = PRICE, model="m") -> dict:
    return json.loads(PROVIDERS[provider].request(asked, model, price))


def test_each_address_belongs_to_one_provider_and_is_encrypted():
    addresses = [one.address for one in PROVIDERS.values()]
    assert len(set(addresses)) == len(addresses)
    assert all(re.fullmatch(r"https://[a-z0-9./]+/v1", address) for address in addresses)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("provider", SAME_FORMAT)
def test_a_call_with_openais_library(world, provider, stream):
    customer = world.customer(provider=provider)
    answer = world.client(customer.gateway_key).chat.completions.create(
        model=f"{provider}/m", messages=HELLO, max_tokens=2000, stream=stream
    )
    if stream:
        text = "".join(piece.choices[0].delta.content or "" for piece in answer)
    else:
        text = answer.choices[0].message.content
    assert text == "hello " * (20 if stream else 50)
    assert world.settled(customer) == REAL_COST
    sent = world.seen()[-1]
    assert sent["address"] == f"/{provider}/v1/chat/completions"
    assert sent["authorization"] == f"Bearer {PROVIDER_KEY}"
    limits = {name: sent["body"].get(name) for name in ("max_tokens", "max_completion_tokens")}
    assert sorted(limits.values(), key=str) == [2000, None], "one limit for the output"
    assert sent["body"].get("stream_options") == ({"include_usage": True} if stream else None)


def what_happens(provider: str, field: str) -> str:
    """Tried out, not read from a list."""
    needs = {"tool_choice": "tools"}
    base: dict = {needs[field]: PASSED_ON[needs[field]]} if field in needs else {}
    try:
        with_it = body_for(provider, ask(**base, **{field: PASSED_ON[field]}))
    except Refusal as refusal:
        assert refusal.status == 400
        assert refusal.body["error"]["param"] == field
        return "refused"
    return "left out" if with_it == body_for(provider, ask(**base)) else "sent"


def guide_table() -> dict[str, dict[str, str]]:
    rows = [
        [cell.strip().strip("`") for cell in line.strip("|\n").split("|")]
        for line in GUIDE.read_text().split("## Fields")[1].split("## Messages")[0].splitlines()
        if line.startswith("|")
    ]
    head, _, *fields = rows
    return {row[0]: dict(zip(head[1:], row[1:], strict=True)) for row in fields}


def test_the_guide_says_what_happens_with_each_field():
    fields = sorted(set(PASSED_ON) - {"messages"})
    found = {f: {p: what_happens(p, f) for p in PROVIDERS} for f in fields}
    assert guide_table() == found
    assert set(ChatRequest.model_fields) == {*fields, "messages", *HANDLED}


@pytest.mark.parametrize("provider", ["nvidia", "groq", "wandb"])
def test_messages_have_only_what_these_providers_describe(provider):
    talk = [{k: v for k, v in message.items() if k != "name"} for message in TALK]
    call = TALK[3]["tool_calls"][0]
    assert body_for(provider, ask(messages=talk))["messages"] == [
        {"role": "system", "content": "Be short."},
        {"role": "system", "content": "Use tools."},
        {"role": "user", "content": "Weather?"},
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "content": "rain", "tool_call_id": "call_1"},
        {"role": "assistant", "content": "Rain."},
        {"role": "assistant", "content": "No."},
        {"role": "user", "content": "Thanks"},
    ]
    with pytest.raises(Refusal, match="name of a speaker"):
        body_for(provider, ask(messages=TALK))


def test_a_field_without_effect_is_no_reason_to_refuse():
    nothing = {"frequency_penalty": 0, "logprobs": False, "logit_bias": {}, "top_logprobs": 0}
    assert body_for("groq", ask(**nothing)) == body_for("groq", ask())
    text = {"response_format": {"type": "text"}, "parallel_tool_calls": True}
    assert body_for("nvidia", ask(**text)) == body_for("nvidia", ask())


@pytest.mark.parametrize(
    ("provider", "stays"), [("openai", True), ("groq", True), ("nvidia", False), ("wandb", False)]
)
def test_strict_tools(provider, stays):
    function = body_for(provider, ask(tools=[WEATHER]))["tools"][0]["function"]
    assert ("strict" in function) == stays


THOUGHTS = {
    "reasoning": "The app should not send this on.",
    "reasoning_content": None,
    "tool_calls": [],
    "reasoning_details": [{"type": "reasoning.encrypted", "data": "abc"}],
}


@pytest.mark.parametrize("provider", SAME_FORMAT)
def test_an_answer_with_thoughts_can_be_sent_back(provider):
    """Several providers add them, and OpenAI's library keeps them in the message."""
    talk = [*HELLO, {"role": "assistant", "content": "hi", **THOUGHTS}]
    sent = body_for(provider, ask(messages=talk))["messages"][1]
    details = {"reasoning_details": THOUGHTS["reasoning_details"]}
    expected = {"role": "assistant", "content": "hi"}
    assert sent == (expected | details if provider == "openrouter" else expected)


@pytest.mark.parametrize("nothing", [None, []])
@pytest.mark.parametrize("provider", SAME_FORMAT)
def test_an_answer_without_tool_calls_can_be_sent_back(provider, nothing):
    """OpenAI's library writes null, some providers an empty list. OpenRouter describes neither."""
    talk = [*HELLO, {"role": "assistant", "content": "hi", "tool_calls": nothing}]
    sent = body_for(provider, ask(messages=talk))["messages"][1]
    assert sent == {"role": "assistant", "content": "hi"}


def test_openrouter_may_not_choose_a_seller_that_costs_more_than_we_reserve():
    body = body_for("openrouter", ask())
    assert body["provider"] == {
        "require_parameters": True,
        "max_price": {"prompt": "0.150000000", "completion": "0.750000000", "request": "0"},
    }
    assert (body["max_tokens"], body["service_tier"]) == (4096, "default")
    assert body["plugins"] == [{"id": "web", "enabled": False}]
    assert body_for("openrouter", ask(), price=None)["provider"] == {"require_parameters": True}


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("openai", "gpt-4o-search-preview"),
        ("openai", "o3-deep-research"),
        ("groq", "groq/compound"),
        ("groq", "compound-beta-mini"),
        ("openrouter", "openai/gpt-5.2:online"),
        ("openrouter", "openai/gpt-5.2:nitro:ONLINE"),
        ("openrouter", "openai/gpt-5.2:freeze"),
        ("openrouter", "@preset/cheap"),
        ("openrouter", "openai/gpt-5.2@preset/cheap"),
        ("openrouter", "OpenRouter/fusion"),
        ("openrouter", "perplexity/sonar"),
        ("openrouter", "Perplexity/sonar-pro-search:floor"),
        ("openrouter", "openai/gpt-4o-search-preview"),
        ("openrouter", "openai/o3-deep-research"),
    ],
)
def test_a_model_that_costs_more_than_its_tokens_needs_a_free_key(provider, model):
    with pytest.raises(Refusal) as problem:
        body_for(provider, ask(), model=model)
    assert problem.value.body["error"]["code"] == "model_without_price"
    assert body_for(provider, ask(), price=None, model=model)["model"] == model


@pytest.mark.parametrize(
    "model", ["~qwen/latest", "a/b:free", "a/b:nitro:exacto", "a/b-1.2:tee", "relace/relace-search"]
)
def test_openrouters_other_names_work_with_a_paid_key(model):
    assert body_for("openrouter", ask(), model=model)["model"] == model


@pytest.mark.parametrize(
    ("cost", "charged"),
    [
        (0.5, 500_000_000),
        (0.0000000001, 13 * 150 + 1000 * 750),  # we never charge less than the tokens
        (-1, 13 * 150 + 1000 * 750),
        ("much", 13 * 150 + 1000 * 750),
        (None, 13 * 150 + 1000 * 750),
    ],
)
def test_a_bill_above_the_tokens_is_charged(world, cost, charged):
    usage = {"prompt_tokens": 13, "completion_tokens": 1000, "cost": cost}
    answer = json.dumps({"choices": [], "usage": usage})
    text = json.dumps({"status": 200, "body": answer})
    body = {"model": "openrouter/says", "messages": [{"role": "user", "content": text}]}
    customer = world.customer(provider="openrouter")
    assert post(world, customer.gateway_key, body).status_code == 200
    assert world.settled(customer) == charged


def test_no_reservation_for_a_field_that_is_refused(world):
    customer = world.customer(provider="groq")
    before = len(world.seen())
    body = {"model": "groq/m", "messages": HELLO, "logprobs": True}
    answer = post(world, customer.gateway_key, body)
    assert (answer.status_code, answer.json()["error"]["param"]) == (400, "logprobs")
    assert world.settled(customer) == 0
    assert len(world.seen()) == before


def test_the_request_is_read_the_same_for_all():
    body = json.dumps({"model": "groq/openai/gpt-oss-20b", "messages": HELLO}).encode()
    assert read_request(body).model == "groq/openai/gpt-oss-20b"
