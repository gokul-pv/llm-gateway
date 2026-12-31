"""Control API: used by people, through the web page. It can never decrypt provider keys."""

import contextlib
import logging
import os
from collections.abc import AsyncIterator

import httpx2
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from backend.control import (
    account,
    fallbacks,
    gateway_keys,
    login,
    logs,
    metrics,
    prices,
    provider_keys,
    rate_limits,
    usage,
)
from backend.control.page import FOLDER, Page, problem_answer, read_page
from backend.control.sessions import LoginNeeded
from backend.shared.keys import public_key_from_text
from backend.shared.service import health, log_no_addresses, open_pool
from backend.shared.settings import ControlSettings, load_settings
from backend.shared.telemetry import open_telemetry

log = logging.getLogger(__name__)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.settings = load_settings(os.environ, ControlSettings)
    app.state.public_key = public_key_from_text(app.state.settings.encryption_key)
    app.state.attempts = login.Attempts()
    app.state.page = read_page()
    if not app.state.page:
        log.warning("there is no web page in %s, only the API; see docs/guides/setup.md", FOLDER)
    log_no_addresses()
    # A redirect could carry our secret or GitHub's token elsewhere, so we never follow one.
    github = httpx2.AsyncClient(timeout=10, follow_redirects=False)
    async with (
        open_pool(app.state.settings) as app.state.pool,
        github as app.state.github,
        open_telemetry(app.state.settings, "control", app.state.pool),
    ):
        yield


async def wrong_request(request: Request, problem: Exception) -> JSONResponse:
    """FastAPI's own answer repeats what was sent, and that can be a key in the wrong place."""
    return JSONResponse({"detail": "This request is not valid."}, status_code=422)


async def refusal(request: Request, problem: Exception) -> Response:
    assert isinstance(problem, HTTPException)  # noqa: S101  for the type checker
    if request.url.path == login.CALLBACK:
        return problem_answer(request, problem.status_code, problem.detail)
    return JSONResponse({"detail": problem.detail}, problem.status_code)


app = FastAPI(
    title="LLM gateway control API",
    lifespan=lifespan,
    openapi_url=None,  # nobody needs the built-in documentation pages
    exception_handlers={RequestValidationError: wrong_request, HTTPException: refusal},
    redirect_slashes=False,  # such a redirect uses the host name that the caller sent
    # FastAPI has traces of its own, with addresses and the texts of errors, and an environment
    # variable that sends them away. Ours are in backend/shared/telemetry.py.
    telemetry={
        "tracing": False,
        "metrics": False,
        "logs": False,
        "operation_spans": False,
        "auto_configure": False,
    },
)
app.add_middleware(LoginNeeded)
app.add_middleware(Page)  # added last, so it comes first
app.include_router(login.router)
app.include_router(gateway_keys.router)
app.include_router(provider_keys.router)
app.include_router(prices.router)
app.include_router(fallbacks.router)
app.include_router(account.router)
app.include_router(usage.router)
app.include_router(logs.router)
app.include_router(rate_limits.router)
app.include_router(metrics.router)
app.add_route("/health", health)
