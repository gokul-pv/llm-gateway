"""The real gateway, with two changes: the providers are pretend ones, and a test can make
the time limits shorter.

This swap lives in the tests on purpose. A setting for it in the product would be a way to
send people's keys to another address.
"""

import dataclasses
import json
import os

from backend.gateway import limits, providers

for name, real in providers.PROVIDERS.items():
    assert dataclasses.is_dataclass(real) and not isinstance(real, type)
    down = json.loads(os.environ.get("PRETEND_DOWN", "{}"))
    pretend = f"{down.get(name, os.environ['PRETEND_PROVIDER'])}/{name}/v1"
    providers.PROVIDERS[name] = dataclasses.replace(real, address=pretend)
for name, value in json.loads(os.environ.get("PRETEND_LIMITS", "{}")).items():
    assert hasattr(limits, name)
    setattr(limits, name, value)

from backend.gateway.app import app  # noqa: E402, F401
