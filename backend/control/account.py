"""See what was changed in the account, and delete the account."""

from datetime import datetime

import asyncpg
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from backend.control.sessions import SESSION, database, hash_token, read_cookie, remove_cookie
from backend.gateway.ledger import STOP_NEW_CALLS, WAIT_FOR_SETTLING

router = APIRouter()
TRIES = 3
NEWEST = 500

# A price or a backup that was removed later is still in its table, so every entry has its name.
ENTRIES = """
SELECT a.created_at AS at, a.action, coalesce(
    g.name, k.provider, p.provider || '/' || p.model, f.model || ' -> ' || f.backup,
    l.model
) AS subject
FROM audit_log a
LEFT JOIN gateway_keys g ON g.id = a.subject_id AND g.workspace_id = $1
LEFT JOIN provider_keys k ON k.id = a.subject_id AND k.workspace_id = $1
LEFT JOIN own_prices p ON p.id = a.subject_id AND p.workspace_id = $1
LEFT JOIN fallbacks f ON f.id = a.subject_id AND f.workspace_id = $1
LEFT JOIN own_limits l ON l.id = a.subject_id AND l.workspace_id = $1
WHERE a.workspace_id = $1 ORDER BY a.created_at DESC, a.id LIMIT $2
"""


class Entry(BaseModel):
    at: datetime
    action: str
    subject: str


@router.get("/audit-log")
async def show(request: Request) -> list[Entry]:
    """The newest entries. It says that a cap changed, but not to what."""
    async with database(request) as connection:
        rows = await connection.fetch(ENTRIES, request.state.login.workspace, NEWEST)
    return [Entry(**row) for row in rows]


@router.post("/account/delete", status_code=204)
async def delete(request: Request) -> Response:
    """All at once and for good: keys, apps, calls, entries, sessions and the GitHub number.

    A call that is running goes to its end, but nobody writes down its cost any more.
    """
    session = hash_token(read_cookie(request, SESSION))
    workspace = request.state.login.workspace
    # Much longer than usual, because there can be millions of calls.
    async with database(request, seconds=60) as connection:
        for attempt in range(1, TRIES + 1):
            try:
                async with connection.transaction():
                    await connection.execute(STOP_NEW_CALLS, workspace)
                    await connection.execute(WAIT_FOR_SETTLING, workspace)
                    deleted = await connection.fetchval("SELECT delete_account($1)", session)
                break
            except asyncpg.DeadlockDetectedError:
                # The same user changes a key at this moment: that has a row that we need, and needs
                # one that we have. Calls cannot do this, see STOP_NEW_CALLS.
                if attempt == TRIES:
                    raise
        if not deleted:  # the session ended in the meantime. This also takes back the trace.
            raise HTTPException(401, "Please sign in.")
    response = Response(status_code=204)
    remove_cookie(response, request.app.state.settings, SESSION)
    return response
