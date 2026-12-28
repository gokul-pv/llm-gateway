"""The real control API, with one change: GitHub is the pretend one.

Like the swap in pretend_gateway.py, this lives in the tests on purpose. A setting for it in
the product would be a way to sign in as anyone.
"""

import os

from backend.control import github

PRETEND = os.environ["PRETEND_GITHUB"]
github.AUTHORIZE = f"{PRETEND}/login/oauth/authorize"
github.TOKEN = f"{PRETEND}/login/oauth/access_token"
github.USER = f"{PRETEND}/user"

from backend.control.app import app  # noqa: E402, F401
