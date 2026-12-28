"""What both programs share: starting up and saying whether they are healthy."""

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator

import asyncpg
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.shared.settings import load_settings


@contextlib.asynccontextmanager
async def lifespan(app: Starlette) -> AsyncIterator[None]:
    settings = load_settings(os.environ)
    async with asyncpg.create_pool(settings.database_url.get_secret_value()) as pool:
        app.state.pool = pool
        yield


async def health(request: Request) -> JSONResponse:
    try:
        async with asyncio.timeout(2):
            await request.app.state.pool.fetchval("SELECT 1")
    except Exception:  # whatever went wrong, the answer is the same: not healthy
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    return JSONResponse({"status": "ok"})
