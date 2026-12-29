"""How keys are stored. Both programs use this, each with its own half.

Provider keys are sealed with HPKE (RFC 9180), a standard way to encrypt with a key pair:
the control API has the public half and can only seal, the gateway has the private half and
can open. The owner and the provider are part of the seal, so a key that is moved to
another customer does not open. See docs/decisions/0012-key-pair.md.
"""

import base64
import hashlib
import re
import secrets
from uuid import UUID

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.hpke import AEAD, KDF, KEM, Suite
from pydantic import SecretStr

SUITE = Suite(KEM.X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM)
# Nothing that could change an address or a header.
KEY_SHAPE = re.compile(r"[A-Za-z0-9._-]{8,512}")
PUBLIC_PREFIX = "public-"


# Secret scanners can search for llmgw_[0-9a-f]{64}. Never change it: old keys keep this shape.
GATEWAY_KEY_PREFIX = "llmgw_"


def new_gateway_key() -> str:
    return GATEWAY_KEY_PREFIX + secrets.token_hex(32)  # 256 random bits


def hash_gateway_key(key: str) -> bytes:
    """A plain hash is enough: the key is 256 random bits, so nobody can guess it."""
    return hashlib.sha256(key.encode()).digest()


def _belongs_to(workspace: UUID, provider: str) -> bytes:
    return f"llm-gateway provider key v1|{workspace}|{provider}".encode()


def seal_provider_key(public: X25519PublicKey, workspace: UUID, provider: str, key: str) -> bytes:
    if not KEY_SHAPE.fullmatch(key):
        raise ValueError("this does not look like a provider key")
    return SUITE.encrypt(key.encode(), public, info=_belongs_to(workspace, provider))


def open_provider_key(
    private: X25519PrivateKey, workspace: UUID, provider: str, sealed: bytes
) -> SecretStr:
    return SecretStr(SUITE.decrypt(sealed, private, info=_belongs_to(workspace, provider)).decode())


def private_key_text(private: X25519PrivateKey) -> str:
    return base64.b64encode(private.private_bytes_raw()).decode()


def private_key_from_text(text: str) -> X25519PrivateKey:
    return X25519PrivateKey.from_private_bytes(base64.b64decode(text, validate=True))


def public_key_text(public: X25519PublicKey) -> str:
    """With a prefix, because the two halves look the same otherwise and must not be swapped."""
    return PUBLIC_PREFIX + base64.b64encode(public.public_bytes_raw()).decode()


def public_key_from_text(text: str) -> X25519PublicKey:
    if not text.startswith(PUBLIC_PREFIX):
        raise ValueError("this is not the public half")
    raw = base64.b64decode(text.removeprefix(PUBLIC_PREFIX), validate=True)
    return X25519PublicKey.from_public_bytes(raw)


if __name__ == "__main__":  # python -m backend.shared.keys
    new = X25519PrivateKey.generate()
    print("LLM_GATEWAY_DECRYPTION_KEY=" + private_key_text(new))
    print("LLM_GATEWAY_ENCRYPTION_KEY=" + public_key_text(new.public_key()))
