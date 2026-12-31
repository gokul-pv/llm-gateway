"""The real gateway with a pretend KMS. As in pretend_gateway.py, the swap lives in the tests."""

import os

from backend.gateway import kms

kms.ADDRESS = os.environ["PRETEND_KMS"]

from backend.gateway.app import app  # noqa: E402, F401
