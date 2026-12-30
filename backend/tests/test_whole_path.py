"""Checkpoint 1: everything a new user does, through the two real programs and nothing else.

GitHub and the providers are pretend ones, and only the prices are put into the database first.
"""

import time
from collections.abc import Iterator

import openai
import pytest

from backend.gateway.providers import PROVIDERS
from backend.tests.customer import add_customer
from backend.tests.test_first_call import DOLLAR, HELLO, REAL_COST
from backend.tests.test_gateway_keys import create
from backend.tests.test_login import Browser
from backend.tests.test_own_prices import set_price
from backend.tests.test_provider_keys import Both, add, both_programs

GEMINI = "plain"  # the name of a recorded answer


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[Both]:
    with both_programs(postgres_server, app_user) as found:
        for provider in PROVIDERS:
            add_customer(found.database, 1, (GEMINI if provider == "gemini" else "m",), provider)
        # Somebody whose calls are still there when all others have deleted theirs.
        assert ask(found, add_customer(found.database, DOLLAR).gateway_key, "openai/m", False)
        yield found


def ask(world: Both, key: str, model: str, stream: bool) -> str:
    """With OpenAI's own library. Only the address and the key are ours."""
    client = openai.OpenAI(base_url=f"{world.gateway}/v1", api_key=key, max_retries=0)
    if not stream:
        answer = client.chat.completions.create(model=model, messages=HELLO)
        return answer.choices[0].message.content or ""
    chunks = client.chat.completions.create(model=model, messages=HELLO, stream=True)
    return "".join(c.choices[0].delta.content or "" for c in chunks if c.choices)


def settled(user: Browser) -> dict:
    """The only provider key, as soon as no call is open: the cost comes after the last piece."""
    deadline = time.monotonic() + 5
    while (key := user.get("/provider-keys").json()[0])["reserved_nanos"]:
        assert time.monotonic() < deadline, "the call was never settled"
    return key


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_new_user_calls_every_provider(world, provider):
    model = f"{provider}/{GEMINI if provider == 'gemini' else 'm'}"
    user = world.browser()
    user.sign_in("ann")
    app = create(user, "my app")["key"]

    # A free key: the call works at once, and costs nothing.
    key = add(user, {"provider": provider, "key": "fake-key-of-ann", "free": True})
    assert ask(world, app, model, stream=False)
    assert user.get("/provider-keys").json()[0]["spent_nanos"] == 0

    # The same key as a paid one: the same call costs something, and the cap holds.
    path = f"/provider-keys/{key['id']}"
    user.post(f"{path}/cap", json={"free": False, "cap_nanos": 10 * REAL_COST})
    assert ask(world, app, model, stream=provider != "gemini")
    shown = settled(user)
    assert 0 < shown["spent_nanos"] <= shown["cap_nanos"]
    user.post(f"{path}/cap", json={"free": False, "cap_nanos": 1})
    with pytest.raises(openai.APIStatusError, match="spending cap"):
        ask(world, app, model, stream=False)

    # A model that we do not know needs a price first.
    user.post(f"{path}/cap", json={"free": False, "cap_nanos": 100 * REAL_COST})
    if provider != "gemini":
        with pytest.raises(openai.BadRequestError, match="no price"):
            ask(world, app, f"{provider}/new-model", stream=False)
        set_price(user, "new-model", provider=provider)
        assert ask(world, app, f"{provider}/new-model", stream=True)

    # And away again. The app's key stops at once.
    assert user.post("/account/delete").status_code == 204
    with pytest.raises(openai.AuthenticationError):
        ask(world, app, model, stream=False)
