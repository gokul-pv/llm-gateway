import uuid

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.bindings._rust import openssl
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from backend.shared.keys import SUITE, open_provider_key, seal_provider_key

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


# The official values for our exact choice of methods: mode 0 (base), kem_id 32 (X25519),
# kdf_id 1 (HKDF-SHA256), aead_id 2 (AES-256-GCM), first message. RFC 9180 prints other
# combinations and links to this file for the rest:
# https://github.com/cfrg/draft-irtf-cfrg-hpke/blob/5f503c564da00b0687b3de75f1dfbdfc4079ad31/test-vectors.json
# (read on 2026-12-28, SHA-256 61fc662f01996cd06d713dacf5e133167bd309a1f329442d53f1e21a47b3ede6)
OFFICIAL = {
    name: bytes.fromhex(value)
    for name, value in {
        "info": "4f6465206f6e2061204772656369616e2055726e",
        "skRm": "497b4502664cfea5d5af0b39934dac72242a74f8480451e1aee7d6a53320333d",
        "pkRm": "430f4b9859665145a6b1ba274024487bd66f03a2dd577d7753c68d7d7d00c00c",
        "enc": "6c93e09869df3402d7bf231bf540fadd35cd56be14f97178f0954db94b7fc256",
        "aad": "436f756e742d30",
        "pt": "4265617574792069732074727574682c20747275746820626561757479",
        "ct": "e5d84cd531cfb583096e7cfa9641bd3079cf3a91cda813c52deb5f512be9931980"
        "a41de125a925cdad859d5b7a",
    }.items()
}


def test_our_encryption_agrees_with_the_official_values():
    """The official message must open with the official private key.

    Every official message carries extra data (aad), which the library's public functions do
    not accept. Its own tests use the inner function below for this, and so do we. The last
    line ties that to the product: what our suite locks, the checked function opens.
    """
    v = OFFICIAL
    checked = openssl.hpke._decrypt_with_aad
    private = X25519PrivateKey.from_private_bytes(v["skRm"])
    assert private.public_key().public_bytes_raw() == v["pkRm"]
    assert checked(SUITE, v["enc"] + v["ct"], private, v["info"], v["aad"]) == v["pt"]

    ours = SUITE.encrypt(v["pt"], private.public_key(), info=v["info"])
    assert checked(SUITE, ours, private, v["info"]) == v["pt"]
