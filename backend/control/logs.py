"""One row for each call, the newest first: numbers and names, because we never store a text."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from backend.control.sessions import database

router = APIRouter()
PAGE = 50

# `failed` means the same as in usage.py; a test compares both.
# The time of the last call seen comes first, so that Postgres begins there in the index. The id
# decides between calls of the same moment. With a million calls a page takes about 1 ms, and 0.2
# seconds if hardly any call fits the filter (measured on a laptop on 2026-12-30).
LOGS = """
SELECT * FROM (
    SELECT c.id, c.created_at AS at, g.name AS app, c.gateway_key_id, c.provider, c.model, c.status,
        coalesce(c.status >= 400 AND c.status <> 499, c.charged_nanos IS NOT NULL) AS failed,
        c.delay_ms, c.total_ms, c.input_tokens, c.output_tokens, c.charged_nanos AS cost_nanos,
        c.backup_of IS NOT NULL AS backup
    FROM calls c LEFT JOIN gateway_keys g ON g.id = c.gateway_key_id AND g.workspace_id = $1
    WHERE c.workspace_id = $1 AND c.created_at <= coalesce($2, 'infinity'::timestamptz)
) found
WHERE ($3::uuid IS NULL OR (at, id) < ($2, $3))
    AND ($4::uuid IS NULL OR gateway_key_id = $4)
    AND ($5::text IS NULL OR provider || '/' || model = $5)
    AND (NOT $6 OR failed)
ORDER BY at DESC, id DESC
LIMIT $7
"""


class LoggedCall(BaseModel):
    id: UUID
    at: datetime
    app: str | None  # None: a call from before we wrote down the app
    provider: str | None  # None: the app asked for one that does not exist
    model: str | None  # None: refused before we knew that there is such a model
    status: int | None  # None: running, or nobody finished it
    failed: bool
    delay_ms: int | None  # until the answer, or the first piece of a stream
    total_ms: int | None  # until the last piece. None: also a call from before we measured it
    input_tokens: int | None
    output_tokens: int | None
    cost_nanos: int | None  # None: running
    backup: bool  # the second try, at the provider that the user chose as a backup


class Logs(BaseModel):
    calls: list[LoggedCall]
    more: bool  # there are older ones


@router.get("/logs")
async def show(
    request: Request,
    before: UUID | None = None,  # the last call that the page has
    app: UUID | None = None,
    model: str | None = None,  # as an app writes it: "provider/model"
    errors: bool = False,
) -> Logs:
    workspace = request.state.login.workspace
    async with database(request) as connection:
        since = None
        if before:
            since = await connection.fetchval(
                "SELECT created_at FROM calls WHERE id = $1 AND workspace_id = $2",
                before,
                workspace,
            )
            if not since:
                raise HTTPException(404, "There is no such call.")
        rows = await connection.fetch(LOGS, workspace, since, before, app, model, errors, PAGE + 1)
    calls = [LoggedCall(**row) for row in rows[:PAGE]]
    return Logs(calls=calls, more=len(rows) > PAGE)


@router.get("/logs/models")
async def models(request: Request) -> list[str]:
    """Every model that has a call, for the filter."""
    async with database(request) as connection:
        rows = await connection.fetch(
            "SELECT DISTINCT provider || '/' || model AS name FROM calls "
            "WHERE workspace_id = $1 AND model IS NOT NULL ORDER BY name",
            request.state.login.workspace,
        )
    return [row["name"] for row in rows]
