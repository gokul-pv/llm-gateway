"""The real control API, with one change: GitHub is the pretend one.

Like the swap in pretend_gateway.py, this lives in the tests on purpose. A setting for it in
the product would be a way to sign in as anyone.
"""

import os
import re

import asyncpg

from backend.control import github

PRETEND = os.environ["PRETEND_GITHUB"]
github.AUTHORIZE = f"{PRETEND}/login/oauth/authorize"
github.TOKEN = f"{PRETEND}/login/oauth/access_token"
github.USER = f"{PRETEND}/user"
github.EMAILS = f"{PRETEND}/user/emails"

if os.environ.get("PRETEND_FORGETS"):
    # Every query of the control API loses its condition for the customer.
    def forgetful(real):
        def send(self, sql, *values, **more):
            sql = re.sub(r"(\w+\.)?workspace_id = \$(\d+)", r"$\2::uuid IS NOT NULL", sql)
            return real(self, sql, *values, **more)

        return send

    for name in ("execute", "fetch", "fetchrow", "fetchval"):
        setattr(asyncpg.Connection, name, forgetful(getattr(asyncpg.Connection, name)))

from backend.control.app import app  # noqa: E402, F401
