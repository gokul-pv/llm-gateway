"""Write down who changed what. The programs can add entries, but not change or read them."""

from typing import Literal
from uuid import UUID

import asyncpg

from backend.control.sessions import Login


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
    ],
    subject: UUID,
) -> None:
    """Use the transaction of the change itself, so there is never one without the other.

    Only ids go in, no text: so an entry cannot contain a key.
    """
    await connection.execute(
        "INSERT INTO audit_log (workspace_id, user_id, action, subject_id) VALUES ($1, $2, $3, $4)",
        login.workspace,
        login.user,
        action,
        subject,
    )
