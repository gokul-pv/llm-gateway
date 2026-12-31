"""How a running program shows what it does: numbers for Prometheus, and traces.

A trace follows one call through its steps, and says how long each took. Both are off unless their
setting is there. Then nothing here is imported, listens or runs.

Whoever may see these must learn nothing about a customer, so nothing here ever holds a text of a
call, a key, a name, an id, an address or the text of an error. See decision 25.
"""

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

import asyncpg

from backend.shared.service import database_answers
from backend.shared.settings import Settings

if TYPE_CHECKING:  # these are slow to import, and most of the time nobody needs them
    from opentelemetry.trace import Tracer
    from prometheus_client import CollectorRegistry

log = logging.getLogger(__name__)

CHECK_SECONDS = 5.0  # between two questions to the database
LAST_SECONDS = 3.0  # to send the last steps when the program ends
STALE_SECONDS = 10.0  # without an answer for so long, the database counts as gone


@dataclass(frozen=True)
class Telemetry:
    numbers: "CollectorRegistry"
    tracer: "Tracer"


@contextlib.asynccontextmanager
async def open_telemetry(
    settings: Settings, program: str, pool: asyncpg.Pool
) -> AsyncIterator[Telemetry | None]:
    """None: both are off."""
    if not settings.metrics_port and not settings.traces_url:
        yield None
        return
    from opentelemetry.trace import NoOpTracer
    from prometheus_client import CollectorRegistry

    numbers = CollectorRegistry()  # not the library's own, which adds numbers about Python
    async with contextlib.AsyncExitStack() as stack:
        tracer: Tracer = NoOpTracer()
        if settings.traces_url:
            tracer = await stack.enter_async_context(
                sending_traces(settings.traces_url, program, settings.version)
            )
        if settings.metrics_port:
            await stack.enter_async_context(watching_database(numbers, pool))
            stack.enter_context(listening(numbers, settings.metrics_port, settings.version))
        yield Telemetry(numbers, tracer)


@contextlib.contextmanager
def listening(numbers: "CollectorRegistry", port: int, version: str) -> Iterator[None]:
    """Its own port and its own threads, so that the public port never shows a number."""
    from prometheus_client import Gauge, disable_created_metrics, start_http_server

    disable_created_metrics()  # a second number beside each one, which nobody reads
    info = Gauge("llm_gateway_info", "Always 1", ["version"], registry=numbers)
    info.labels(version).set(1)
    try:
        server, thread = start_http_server(port, registry=numbers)
    except OSError as problem:  # calls matter more than numbers about them
        log.error("no metrics, port %s cannot be opened: %s", port, type(problem).__name__)
        yield
        return
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@contextlib.asynccontextmanager
async def watching_database(
    numbers: "CollectorRegistry", pool: asyncpg.Pool
) -> AsyncIterator[None]:
    """Asks the database itself, because without calls nobody else would notice that it is gone."""
    from prometheus_client import Gauge

    answered = time.monotonic()  # the program starts only with a database

    async def ask_forever() -> None:
        nonlocal answered
        while True:
            answered = time.monotonic() if await database_answers(pool) else float("-inf")
            await asyncio.sleep(CHECK_SECONDS)

    up = Gauge("llm_gateway_database_up", "1 if the database answers", registry=numbers)
    # By the age of the last answer, so that a question which hangs does not leave a 1 behind.
    up.set_function(lambda: float(time.monotonic() - answered < STALE_SECONDS))
    asking = asyncio.create_task(ask_forever())
    try:
        yield
    finally:
        asking.cancel()


@contextlib.asynccontextmanager
async def sending_traces(url: str, program: str, version: str) -> AsyncIterator["Tracer"]:
    """Finished steps wait in memory, at most 2048 of them, and a thread sends them. If nobody takes
    them they are dropped, so a call never waits for this."""
    import requests
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.sampling import ALWAYS_ON

    session = requests.Session()
    session.trust_env = False  # no proxy and no password from the surroundings
    provider = TracerProvider(
        sampler=ALWAYS_ON,
        # Named here, because the library would add the name of the computer and more.
        resource=Resource({"service.name": f"llm-gateway-{program}", "service.version": version}),
        shutdown_on_exit=False,
    )
    exporter = OTLPSpanExporter(f"{url}/v1/traces", timeout=2, session=session)
    provider.add_span_processor(BatchSpanProcessor(exporter, max_queue_size=2048))
    try:
        yield provider.get_tracer("llm-gateway")
    finally:
        # Sends what is left, but the end of the program does not wait long for that.
        sending = threading.Thread(target=provider.shutdown, daemon=True)
        sending.start()
        await asyncio.to_thread(sending.join, LAST_SECONDS)
