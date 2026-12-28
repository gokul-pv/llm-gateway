"""The real gateway, with two changes: "openai" is the pretend provider, and a test can make
the time limits shorter.

This swap lives in the tests on purpose. A setting for it in the product would be a way to
send people's keys to another address.
"""

import json
import os

from backend.gateway import limits, providers

providers.ADDRESSES["openai"] = os.environ["PRETEND_PROVIDER"] + "/v1"
for name, value in json.loads(os.environ.get("PRETEND_LIMITS", "{}")).items():
    assert hasattr(limits, name)
    setattr(limits, name, value)

from backend.gateway.app import app  # noqa: E402, F401
