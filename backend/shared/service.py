"""What both programs share: the database, and saying whether they are healthy."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

import asyncpg
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.shared.settings import Settings

# True for the owner of the table or its schema, a superuser, and anyone who can act as one of them.
# Also for someone who can delete a workspace: Postgres then deletes its entries as the owner.
# And for someone whom the rules for rows do not stop.
TOO_POWERFUL = """
SELECT pg_has_role($1::text, relowner, 'MEMBER')
    OR pg_has_role($1::text, nspowner, 'MEMBER')
    OR has_table_privilege($1::text, c.oid, 'UPDATE, DELETE, TRUNCATE')
    OR has_any_column_privilege($1::text, c.oid, 'UPDATE')
    OR has_table_privilege($1::text, 'public.workspaces', 'DELETE')
    OR (SELECT rolbypassrls FROM pg_roles WHERE rolname = $1::text)
FROM pg_class c JOIN pg_namespace n ON n.oid = relnamespace
WHERE c.oid = 'public.audit_log'::regclass
"""


# Postgres shows a program only the rows of the customer that this setting names. "*" means all of
# them, and only the gateway uses it. See docs/decisions/0021-accounts.md.
WORKSPACE = "llm_gateway.workspace"


def log_no_addresses() -> None:
    """The server's own access log writes full addresses. GitHub sends its code in one, and an app
    may put its key there by mistake."""
    logging.getLogger("uvicorn.access").disabled = True


@contextlib.asynccontextmanager
async def open_pool(settings: Settings, workspace: str = "") -> AsyncIterator[asyncpg.Pool]:
    """Refuses a user for whom the protections of the database do not count: one who can change the
    audit log, or whom the rules for rows do not stop."""
    async with asyncpg.create_pool(
        settings.database_url.get_secret_value(), server_settings={WORKSPACE: workspace}
    ) as pool:
        if await pool.fetchval(TOO_POWERFUL, await pool.fetchval("SELECT current_user")):
            raise RuntimeError(
                "this database user can change the audit log or see around the rules for rows. Use "
                "a separate one, see docs/guides/setup.md"
            )
        yield pool


async def database_answers(pool: asyncpg.Pool) -> bool:
    try:
        async with asyncio.timeout(2):
            await pool.fetchval("SELECT 1")
    except Exception:  # whatever went wrong, the answer is the same: not healthy
        return False
    return True


async def health(request: Request) -> JSONResponse:
    if await database_answers(request.app.state.pool):
        return JSONResponse({"status": "ok"})
    return JSONResponse({"status": "database unavailable"}, status_code=503)
