"""Control API: used by people, through the web page. It can never decrypt provider keys."""

import contextlib
import os
from collections.abc import AsyncIterator

from fastapi import FastAPI

from backend.shared.service import health, open_pool
from backend.shared.settings import Settings, load_settings


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with open_pool(load_settings(os.environ, Settings)) as app.state.pool:
        yield


# The built-in documentation pages are off: they would be public routes.
app = FastAPI(title="LLM gateway control API", lifespan=lifespan, openapi_url=None)
app.add_route("/health", health)
