"""Write down who changed what. The programs can add and read entries, but not change them."""

from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import HTTPException

from backend.control.sessions import Login

# Anyone with a GitHub account can sign up, and each change keeps a row for good.
CHANGES_A_DAY = 500


async def record(
    connection: asyncpg.Connection,
    login: Login,
    action: Literal[
        "gateway_key_created",
        "gateway_key_cancelled",
        "provider_key_added",
        "provider_key_replaced",
        "provider_key_removed",
        "provider_key_cap_changed",  # also between free and paid
        "own_price_set",
        "own_price_removed",
        "fallback_set",
        "fallback_removed",
        "own_limits_set",
        "own_limits_removed",
    ],
    subject: UUID,
) -> None:
    """Use the transaction of the change itself, so there is never one without the other.

    Only ids go in, no text: so an entry cannot contain a key.
    """
    # Cancelling a stolen key must always work. It is possible only once for each thing added.
    if not action.endswith(("_cancelled", "_removed")):
        today = await connection.fetchval(
            "SELECT count(*) FROM audit_log "
            "WHERE workspace_id = $1 AND created_at > now() - interval '1 day'",
            login.workspace,
        )
        if today >= CHANGES_A_DAY:
            raise HTTPException(429, "Too many changes in one day. Please try again tomorrow.")
    await connection.execute(
        "INSERT INTO audit_log (workspace_id, user_id, action, subject_id) VALUES ($1, $2, $3, $4)",
        login.workspace,
        login.user,
        action,
        subject,
    )
