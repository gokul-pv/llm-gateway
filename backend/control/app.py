"""Control API: used by people, through the web page. It can never decrypt provider keys."""

import contextlib
import logging
import os
from collections.abc import AsyncIterator

import httpx2
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.control import account, fallbacks, gateway_keys, login, prices, provider_keys
from backend.control.sessions import LoginNeeded
from backend.shared.keys import public_key_from_text
from backend.shared.service import health, open_pool
from backend.shared.settings import ControlSettings, load_settings


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.settings = load_settings(os.environ, ControlSettings)
    app.state.public_key = public_key_from_text(app.state.settings.encryption_key)
    app.state.attempts = login.Attempts()
    # The server's own access log writes full addresses, and GitHub sends its code in one.
    logging.getLogger("uvicorn.access").disabled = True
    # A redirect could carry our secret or GitHub's token elsewhere, so we never follow one.
    github = httpx2.AsyncClient(timeout=10, follow_redirects=False)
    async with open_pool(app.state.settings) as app.state.pool, github as app.state.github:
        yield


async def wrong_request(request: Request, problem: Exception) -> JSONResponse:
    """FastAPI's own answer repeats what was sent, and that can be a key in the wrong place."""
    return JSONResponse({"detail": "This request is not valid."}, status_code=422)


app = FastAPI(
    title="LLM gateway control API",
    lifespan=lifespan,
    openapi_url=None,  # nobody needs the built-in documentation pages
    exception_handlers={RequestValidationError: wrong_request},
    redirect_slashes=False,  # such a redirect uses the host name that the caller sent
)
app.add_middleware(LoginNeeded)
app.include_router(login.router)
app.include_router(gateway_keys.router)
app.include_router(provider_keys.router)
app.include_router(prices.router)
app.include_router(fallbacks.router)
app.include_router(account.router)
app.add_route("/health", health)
