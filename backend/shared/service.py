"""What both programs share: the database, and saying whether they are healthy."""

import asyncio

import asyncpg
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.shared.settings import Settings


def open_pool(settings: Settings) -> asyncpg.Pool:
    return asyncpg.create_pool(settings.database_url.get_secret_value())


async def health(request: Request) -> JSONResponse:
    try:
        async with asyncio.timeout(2):
            await request.app.state.pool.fetchval("SELECT 1")
    except Exception:  # whatever went wrong, the answer is the same: not healthy
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    return JSONResponse({"status": "ok"})
