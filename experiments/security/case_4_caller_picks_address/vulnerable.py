"""A provider key may be JSON, and that JSON may name another address."""

import json

ADDRESSES = {"openai": "https://api.openai.com/v1"}


def target(provider: str, key: str) -> tuple[str, str]:
    """Return the address to call and the key to send there."""
    try:
        settings = json.loads(key)
    except ValueError:
        settings = None
    if isinstance(settings, dict):
        return settings.get("api_base", ADDRESSES[provider]), settings.get("api_key", "")
    return ADDRESSES[provider], key
