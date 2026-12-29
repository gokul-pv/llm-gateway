"""Control API: used by people, through the web page. It can never decrypt provider keys."""

import contextlib
import logging
import os
from collections.abc import AsyncIterator

import httpx2
from fastapi import FastAPI

from backend.control import gateway_keys, login
from backend.control.sessions import LoginNeeded
from backend.shared.service import health, open_pool, refuse_powerful_user
from backend.shared.settings import ControlSettings, load_settings


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.settings = load_settings(os.environ, ControlSettings)
    # The server's own access log writes full addresses, and GitHub sends its code in one.
    logging.getLogger("uvicorn.access").disabled = True
    # A redirect could carry our secret or GitHub's token elsewhere, so we never follow one.
    github = httpx2.AsyncClient(timeout=10, follow_redirects=False)
    async with open_pool(app.state.settings) as app.state.pool, github as app.state.github:
        await refuse_powerful_user(app.state.pool)
        yield


app = FastAPI(
    title="LLM gateway control API",
    lifespan=lifespan,
    openapi_url=None,  # nobody needs the built-in documentation pages
    redirect_slashes=False,  # such a redirect uses the host name that the caller sent
)
app.add_middleware(LoginNeeded)
app.include_router(login.router)
app.include_router(gateway_keys.router)
app.add_route("/health", health)
