"""Gateway: used by apps. It forwards calls, so it stays on plain Starlette for speed."""

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator

import httpx2
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.routing import Route

from backend.gateway import limits
from backend.gateway.errors import Refusal, mistake_answer, refusal_answer, routing_answer
from backend.gateway.forward import Completions
from backend.gateway.kms import decryption_key
from backend.gateway.ledger import Ledger
from backend.gateway.models import models
from backend.gateway.watch import NotWatching, Watcher
from backend.shared.service import health, log_no_addresses, open_pool
from backend.shared.settings import GatewaySettings, load_settings
from backend.shared.telemetry import open_telemetry


@contextlib.asynccontextmanager
async def lifespan(app: Starlette) -> AsyncIterator[None]:
    settings = load_settings(os.environ, GatewaySettings)
    log_no_addresses()
    app.state.private_key = decryption_key(settings)
    timeout = httpx2.Timeout(
        limits.PROVIDER_SILENCE_SECONDS,
        connect=limits.CONNECT_SECONDS,
        write=limits.PROVIDER_SEND_SECONDS,
        pool=limits.POOL_SECONDS,
    )
    # A redirect could carry a key to another address, so we never follow one.
    client = httpx2.AsyncClient(
        timeout=timeout,
        limits=httpx2.Limits(
            max_connections=limits.PROVIDER_CONNECTIONS, max_keepalive_connections=100
        ),
        follow_redirects=False,
    )
    async with (
        open_pool(settings, "*") as app.state.pool,
        client as app.state.client,
        open_telemetry(settings, "gateway", app.state.pool) as telemetry,
    ):
        app.state.watcher = Watcher(telemetry) if telemetry else NotWatching()
        app.state.ledger = Ledger(app.state.pool, app.state.watcher.gave_up)
        giving_up = asyncio.create_task(app.state.ledger.give_up_forever())
        yield
        giving_up.cancel()


app = Starlette(
    routes=[
        Route("/health", health),
        Route("/v1/chat/completions", Completions(), methods=["POST"]),
        Route("/v1/models", models, methods=["GET"]),
    ],
    lifespan=lifespan,
    exception_handlers={
        Refusal: refusal_answer,
        HTTPException: routing_answer,
        Exception: mistake_answer,
    },
)
# An address with a "/" too many is unknown, like any other. We redirect nobody.
app.router.redirect_slashes = False
