"""What an app sees when it asks for the models."""

from collections.abc import Iterator

import httpx2
import openai
import pytest

from backend.gateway.providers import PROVIDERS
from backend.tests.customer import query
from backend.tests.test_first_call import World, post, running
from experiments.common.processes import new_database


@pytest.fixture(scope="module")
def world(postgres_server, app_user) -> Iterator[World]:
    with new_database(postgres_server) as database, running(database, app_user) as found:
        yield found


def listed(world: World, key: str) -> list[str]:
    return [model.id for model in world.client(key).models.list()]


def test_an_app_sees_the_models_that_it_can_call(world):
    groq, gemini = (world.customer(provider=name) for name in ("groq", "gemini"))
    assert "groq/m" in listed(world, groq.gateway_key)
    assert all(name.startswith("groq/") for name in listed(world, groq.gateway_key))
    assert all(name.startswith("gemini/") for name in listed(world, gemini.gateway_key))
    # Each one is really accepted as it is written there.
    body = {"model": "groq/m", "messages": [{"role": "user", "content": "x"}]}
    assert post(world, groq.gateway_key, body).status_code == 200

    query(
        world.database,
        "UPDATE provider_keys SET encrypted_key = NULL WHERE id = $1",
        groq.provider_key,
    )
    assert listed(world, groq.gateway_key) == []


def test_models_without_a_price_are_listed_only_for_a_free_key(world):
    nvidia = world.customer(provider="nvidia")
    model = PROVIDERS["nvidia"].without_price[0]
    priced = set(listed(world, nvidia.gateway_key))
    unpriced = {f"nvidia/{name}" for name in PROVIDERS["nvidia"].without_price}
    assert not priced & unpriced
    body = {"model": f"nvidia/{model}", "messages": [{"role": "user", "content": "x"}]}
    assert post(world, nvidia.gateway_key, body).status_code == 400

    query(world.database, "UPDATE provider_keys SET free = true WHERE id = $1", nvidia.provider_key)
    assert set(listed(world, nvidia.gateway_key)) == priced | unpriced
    assert post(world, nvidia.gateway_key, body).status_code == 200


def test_the_list_needs_a_gateway_key(world):
    with pytest.raises(openai.AuthenticationError):
        listed(world, "fake-key")
    assert httpx2.get(f"{world.url}/v1/models").status_code == 401
