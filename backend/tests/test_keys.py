import uuid

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from backend.shared.keys import open_provider_key, seal_provider_key

PRIVATE = X25519PrivateKey.generate()
OWNER = uuid.uuid4()
KEY = "sk-planted-provider-key"


def test_sealed_key_opens_only_for_the_same_owner_and_provider():
    sealed = seal_provider_key(PRIVATE.public_key(), OWNER, "openai", KEY)
    assert KEY.encode() not in sealed
    assert open_provider_key(PRIVATE, OWNER, "openai", sealed).get_secret_value() == KEY
    for private, owner, provider, stored in [
        (PRIVATE, uuid.uuid4(), "openai", sealed),
        (PRIVATE, OWNER, "anthropic", sealed),
        (X25519PrivateKey.generate(), OWNER, "openai", sealed),
        (PRIVATE, OWNER, "openai", sealed[:-1] + bytes([sealed[-1] ^ 1])),
    ]:
        with pytest.raises(InvalidTag):
            open_provider_key(private, owner, provider, stored)


def test_the_same_key_looks_different_each_time():
    first, second = (
        seal_provider_key(PRIVATE.public_key(), OWNER, "openai", KEY) for _ in range(2)
    )
    assert first != second


@pytest.mark.parametrize("key", ["", "short", KEY + "\r\nHost: evil", KEY + "é", KEY * 100])
def test_text_that_cannot_be_a_key_is_refused_without_showing_it(key):
    with pytest.raises(ValueError, match="does not look like a provider key") as problem:
        seal_provider_key(PRIVATE.public_key(), OWNER, "openai", key)
    assert KEY not in str(problem.value)
