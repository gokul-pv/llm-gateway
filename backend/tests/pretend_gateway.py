"""The real gateway, with one change: "openai" is the pretend provider.

This swap lives in the tests on purpose. A setting for it in the product would be a way to
send people's keys to another address.
"""

import os

from backend.gateway import providers

providers.ADDRESSES["openai"] = os.environ["PRETEND_PROVIDER"] + "/v1"

from backend.gateway.app import app  # noqa: E402, F401
