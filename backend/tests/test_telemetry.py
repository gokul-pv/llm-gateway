"""Numbers and traces: right, off by default, silent about customers, and never in the way."""

import subprocess
import sys
import time
from urllib.parse import urlsplit

import httpx2
import pytest

from backend.tests.customer import gateway_settings
from backend.tests.database import prepare
from backend.tests.test_apps import DISCONNECT, GITHUB
from experiments.common.processes import ROOT, clean_env, free_port, on_postgres, running_app

UP = "llm_gateway_database_up"


OFF = """
import asyncio, sys
from {module} import app

async def main():
    said = asyncio.Queue()
    events = asyncio.Queue()
    events.put_nowait({{"type": "lifespan.startup"}})
    scope = {{"type": "lifespan", "asgi": {{"version": "3.0"}}, "state": {{}}}}
    running = asyncio.create_task(app(scope, events.get, said.put))
    assert (await said.get())["type"] == "lifespan.startup.complete"
    print(len(asyncio.all_tasks()))
    print([m for m in sys.modules if m.startswith({names})])
    events.put_nowait({{"type": "lifespan.shutdown"}})
    await running

asyncio.run(main())
"""


@pytest.mark.parametrize(("program", "tasks"), [("control", 2)])
def test_off_means_that_nothing_is_imported_or_runs(database_url, app_user, program, tasks):
    """Two tasks are the script and the program. The gateway also looks for unfinished calls."""
    settings = gateway_settings(prepare(database_url, app_user), "")
    if program == "control":
        settings = {"LLM_GATEWAY_DATABASE_URL": settings["LLM_GATEWAY_DATABASE_URL"]} | GITHUB
    # FastAPI always imports the small "opentelemetry" package. This would make it send traces.
    settings |= {"FASTAPI_OTEL_AUTO_CONFIGURE": "true"}
    settings |= {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:1"}
    names = ("opentelemetry.sdk", "opentelemetry.exporter", "prometheus_client", "requests")
    script = OFF.format(module=f"backend.{program}.app", names=names)
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=clean_env(**settings),
        capture_output=True,
        text=True,
    )
    assert done.stdout == f"{tasks}\n[]\n", done.stderr


@pytest.mark.parametrize("program", ["control"])
def test_a_database_that_is_gone_shows_without_any_call(
    postgres_server, database_url, app_user, program
):
    port = free_port()
    settings = gateway_settings(prepare(database_url, app_user), "http://127.0.0.1:1")
    module = "backend.tests.pretend_gateway:app"
    if program == "control":
        settings = {"LLM_GATEWAY_DATABASE_URL": settings["LLM_GATEWAY_DATABASE_URL"]} | GITHUB
        module = "backend.control.app:app"
    name = urlsplit(database_url).path[1:]
    assert name.startswith("llm_gateway_test_")
    with running_app(module, 1, LLM_GATEWAY_METRICS_PORT=str(port), **settings):

        def wait_for(value: str) -> None:
            deadline = time.monotonic() + 20
            while f"{UP} {value}\n" not in httpx2.get(f"http://127.0.0.1:{port}/").text:
                assert time.monotonic() < deadline
                time.sleep(0.1)

        wait_for("1.0")
        on_postgres(postgres_server, f"ALTER DATABASE {name} ALLOW_CONNECTIONS false")
        on_postgres(postgres_server, DISCONNECT.format(name=name))
        wait_for("0.0")
        on_postgres(postgres_server, f"ALTER DATABASE {name} ALLOW_CONNECTIONS true")
        wait_for("1.0")
