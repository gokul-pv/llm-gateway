"""What both programs share: the database, and saying whether they are healthy."""

import asyncio

import asyncpg
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.shared.settings import Settings

# True for the owner of the table or its schema, a superuser, and anyone who can act as one of them.
# Also for someone who can delete a workspace: Postgres then deletes its entries as the owner.
CAN_CHANGE_LOG = """
SELECT pg_has_role($1::text, relowner, 'MEMBER')
    OR pg_has_role($1::text, nspowner, 'MEMBER')
    OR has_table_privilege($1::text, c.oid, 'UPDATE, DELETE, TRUNCATE')
    OR has_any_column_privilege($1::text, c.oid, 'UPDATE')
    OR has_table_privilege($1::text, 'public.workspaces', 'DELETE')
FROM pg_class c JOIN pg_namespace n ON n.oid = relnamespace
WHERE c.oid = 'public.audit_log'::regclass
"""


def open_pool(settings: Settings) -> asyncpg.Pool:
    return asyncpg.create_pool(settings.database_url.get_secret_value())


async def refuse_powerful_user(pool: asyncpg.Pool) -> None:
    """The audit log is worth nothing if the program that writes it can also change it."""
    if await pool.fetchval(CAN_CHANGE_LOG, await pool.fetchval("SELECT current_user")):
        raise RuntimeError(
            "this database user can change the audit log. Use a separate one, see "
            "docs/guides/setup.md"
        )


async def health(request: Request) -> JSONResponse:
    try:
        async with asyncio.timeout(2):
            await request.app.state.pool.fetchval("SELECT 1")
    except Exception:  # whatever went wrong, the answer is the same: not healthy
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    return JSONResponse({"status": "ok"})
