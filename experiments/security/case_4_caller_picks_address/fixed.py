"""Addresses come from our own fixed list. A key is only ever a key.

In the product a Kubernetes network rule also limits outgoing traffic, so one
mistake in this code is not enough to reach an internal address.
"""

import re

ADDRESSES = {"openai": "https://api.openai.com/v1"}
KEY_SHAPE = re.compile(r"[A-Za-z0-9._-]{8,512}")


def target(provider: str, key: str) -> tuple[str, str]:
    if provider not in ADDRESSES:
        raise ValueError("unknown provider")
    if not KEY_SHAPE.fullmatch(key):
        raise ValueError("this does not look like a provider key")
    return ADDRESSES[provider], key
