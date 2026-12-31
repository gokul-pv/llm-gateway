"""Numbers and traces: right, off by default, silent about customers, and never in the way."""

import asyncio
import base64
import json
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx2
import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.trace import NoOpTracer
from prometheus_client import CollectorRegistry

from backend.gateway.forward import Relay
from backend.gateway.watch import Watcher
from backend.shared.keys import seal_provider_key
from backend.shared.telemetry import Telemetry
from backend.tests.customer import PRIVATE_KEY, PROVIDER_KEY, Customer, gateway_settings, query
from backend.tests.database import prepare
from backend.tests.test_apps import DISCONNECT, GITHUB
from backend.tests.test_first_call import DOLLAR, HELLO, World, post, running
from experiments.common.processes import (
    ROOT,
    clean_env,
    free_port,
    new_database,
    on_postgres,
    running_app,
)

HOLD_SECONDS = 0.6
ADDED = "llm_gateway_added_delay_seconds"
RESERVE = "llm_gateway_reserve_seconds"
FULL = "llm_gateway_charged_in_full_total"
UP = "llm_gateway_database_up"


@dataclass
class Collector:
    """Receives traces as Jaeger does."""

    url: str = ""
    raw: bytes = b""
    spans: list = field(default_factory=list)
    news: threading.Condition = field(default_factory=threading.Condition)

    def trace(self, wanted: Callable[[list], bool]) -> list:
        """The spans of the one trace that is wanted, once all of it has arrived."""

        def find() -> list | None:
            for whole in [span for span in self.spans if not span.parent_span_id]:
                found = [span for span in self.spans if span.trace_id == whole.trace_id]
                if wanted(found):
                    return found
            return None

        with self.news:
            assert self.news.wait_for(find, 20), "the trace did not arrive"
            return find() or []


@contextmanager
def collecting() -> Iterator[Collector]:
    found = Collector()

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            sent = ExportTraceServiceRequest.FromString(body)
            with found.news:
                found.raw += f"{self.path} {self.headers}".encode() + body
                for resource in sent.resource_spans:
                    for scope in resource.scope_spans:
                        found.spans += scope.spans
                found.news.notify_all()
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_: object) -> None: ...

    server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        found.url = f"http://127.0.0.1:{server.server_port}"
        yield found
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@dataclass
class Watched:
    world: World
    port: int
    collector: Collector

    def text(self) -> str:
        return httpx2.get(f"http://127.0.0.1:{self.port}/metrics").text

    def numbers(self) -> dict[str, float]:
        lines = [line.rpartition(" ") for line in self.text().splitlines() if line[0] != "#"]
        return {name: float(value) for name, _, value in lines}

    def change(self, before: dict[str, float]) -> dict[str, float]:
        """What the calls since then added. A stream ends just after its last piece."""
        calls = "llm_gateway_calls_total"
        deadline = time.monotonic() + 5
        while True:
            now = self.numbers()
            changed = {name: now[name] - before[name] for name in now if now[name] != before[name]}
            if any(name.startswith(calls) for name in changed):
                return changed
            assert time.monotonic() < deadline, "no call was counted"
            time.sleep(0.02)

    def cause(self, before: dict[str, float]) -> str:
        changed = self.change(before)
        (cause,) = [name for name in changed if name.startswith("llm_gateway_calls_total")]
        assert changed[cause] == 1
        return cause.split('"')[1]


@contextmanager
def watched(database: str, user: str, **limits: float) -> Iterator[Watched]:
    port = free_port()
    with collecting() as collector:
        more = {"LLM_GATEWAY_METRICS_PORT": str(port), "LLM_GATEWAY_TRACES_URL": collector.url}
        more["LLM_GATEWAY_VERSION"] = "1.2.3"
        with running(database, user, limits, **more) as world:
            yield Watched(world, port, collector)


@pytest.fixture(scope="module")
def on(postgres_server, app_user) -> Iterator[Watched]:
    limits = {"PROVIDER_SILENCE_SECONDS": 1, "LOOK_AGAIN_SECONDS": 0.2}
    with (
        new_database(postgres_server) as database,
        watched(database, app_user, **limits) as found,
    ):
        yield found


def add_backup(on: Watched, customer: Customer) -> None:
    """groq/m for openai/says, with a free key."""
    query(
        on.world.database,
        "INSERT INTO fallbacks (workspace_id, model, backup) VALUES ($1, 'openai/says', 'groq/m')",
        customer.workspace,
    )
    sealed = seal_provider_key(PRIVATE_KEY.public_key(), customer.workspace, "groq", PROVIDER_KEY)
    query(
        on.world.database,
        "INSERT INTO provider_keys (workspace_id, provider, encrypted_key, free) "
        "VALUES ($1, 'groq', $2, true)",
        customer.workspace,
        sealed,
    )


def says(status: int) -> list:
    return [{"role": "user", "content": json.dumps({"status": status})}]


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


@pytest.mark.parametrize(("program", "tasks"), [("gateway", 3), ("control", 2)])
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


def test_the_numbers_have_their_own_port_and_all_begin_at_once(on):
    assert httpx2.get(f"{on.world.url}/metrics").status_code == 404
    names = {re.split(r"[{ ]", line)[0] for line in on.text().splitlines() if line[0] != "#"}
    histograms = {f"{n}_{part}" for n in (ADDED, RESERVE) for part in ("bucket", "sum", "count")}
    single = {"llm_gateway_calls_total", FULL, UP, "llm_gateway_open_streams", "llm_gateway_info"}
    assert names == histograms | single
    numbers = on.numbers()
    causes = ("none", "caller", "cap", "provider", "gateway", "database")
    assert {f'llm_gateway_calls_total{{cause="{cause}"}}' for cause in causes} <= set(numbers)
    assert numbers['llm_gateway_info{version="1.2.3"}'] == 1
    assert f'{ADDED}_bucket{{le="0.01"}}' in numbers


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("model", "cause"),
    [
        ("m", "none"),
        ("no-price", "caller"),
        ("bad-key", "provider"),
        ("silent", "provider"),
        ("error-in-200", "provider"),
    ],
)
def test_the_cause_of_a_failed_call(on, model, cause, stream):
    before = on.numbers()
    body = {"model": f"openai/{model}", "messages": HELLO, "stream": stream}
    post(on.world, on.world.customer().gateway_key, body)
    assert on.cause(before) == cause


def test_more_causes(on):
    before = on.numbers()
    post(on.world, "fake-wrong")
    assert on.cause(before) == "caller"

    before = on.numbers()
    assert post(on.world, on.world.customer(cap=1000).gateway_key).status_code == 402
    assert on.cause(before) == "cap"

    for status in (400, 402, 429, 500):  # whatever the provider says
        before = on.numbers()
        body = {"model": "openai/says", "messages": says(status)}
        assert post(on.world, on.world.customer().gateway_key, body).status_code == status
        assert on.cause(before) == "provider"


def test_a_stored_key_that_does_not_open_is_our_problem(on):
    owner, other = on.world.customer(), on.world.customer()
    query(
        on.world.database,
        "UPDATE provider_keys SET encrypted_key = "
        "(SELECT encrypted_key FROM provider_keys WHERE id = $1) WHERE id = $2",
        other.provider_key,
        owner.provider_key,
    )
    before = on.numbers()
    assert post(on.world, owner.gateway_key).status_code == 424
    assert on.cause(before) == "gateway"


def test_a_caller_who_leaves_a_stream(on):
    before = on.numbers()
    body = {"model": "openai/silent", "messages": HELLO, "stream": True}
    headers = {"Authorization": f"Bearer {on.world.customer().gateway_key}"}
    address = f"{on.world.url}/v1/chat/completions"
    with httpx2.stream("POST", address, headers=headers, json=body) as answer:
        pieces = answer.iter_raw()  # kept, because without it the stream closes
        next(pieces)
        assert on.numbers()["llm_gateway_open_streams"] == 1
    assert on.cause(before) == "caller"
    assert on.numbers()["llm_gateway_open_streams"] == 0


@contextmanager
def counting() -> Iterator[tuple[Watcher, Callable[[str], float | None]]]:
    numbers = CollectorRegistry()

    def count(cause: str) -> float | None:
        return numbers.get_sample_value("llm_gateway_calls_total", {"cause": cause})

    yield Watcher(Telemetry(numbers, NoOpTracer())), count


def test_a_mistake_of_ours():
    with counting() as (watcher, count):
        with pytest.raises(RuntimeError), watcher.follow(time.monotonic()):
            raise RuntimeError("a mistake")
        assert (count("gateway"), count("none")) == (1, 0)


async def test_a_mistake_of_ours_in_the_middle_of_a_stream():
    """The app sees a broken stream, as if the provider had failed. The numbers know better."""

    async def events():
        yield b'{"choices": []}'
        raise RuntimeError("a mistake")

    async def nothing(*_: object) -> None: ...

    async def receive() -> dict:
        await asyncio.Event().wait()  # the caller stays
        return {}

    with counting() as (watcher, count):
        with watcher.follow(time.monotonic()) as watch:
            call = SimpleNamespace(watch=watch, answered=None, settle=nothing)
            answer = SimpleNamespace(aclose=nothing)
            relay = Relay(answer, call, events(), False, {})  # type: ignore[arg-type]
            await relay({"type": "http"}, receive, nothing)  # type: ignore[arg-type]
        assert (count("gateway"), count("provider"), count("none")) == (1, 0, 0)


def test_a_slow_provider_and_a_slow_caller_are_not_our_delay(on):
    """The pretend provider waits 0.7 seconds before the first piece, or between two of them."""
    customer = on.world.customer()
    for model in ("slow-start", "pause"):
        before, began = on.numbers(), time.monotonic()
        body = {"model": f"openai/{model}", "messages": HELLO, "stream": True}
        assert post(on.world, customer.gateway_key, body).text.endswith("[DONE]\n\n")
        assert time.monotonic() - began > 0.7
        changed = on.change(before)
        assert changed[f"{ADDED}_count"] == 1
        assert 0 < changed[f"{ADDED}_sum"] < 0.35

    before = on.numbers()
    whole = json.dumps({"model": "openai/m", "messages": HELLO}).encode()
    place = urlsplit(on.world.url)
    with socket.create_connection((place.hostname, place.port)) as caller:
        head = f"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Length: {len(whole)}\r\n"
        key = f"Authorization: Bearer {customer.gateway_key}\r\n"
        caller.sendall(f"{head}{key}Content-Type: application/json\r\n\r\n".encode())
        time.sleep(HOLD_SECONDS)
        caller.sendall(whole)
        assert b" 200 " in caller.recv(1000)
    assert 0 < on.change(before)[f"{ADDED}_sum"] < 0.35


@pytest.mark.parametrize("stream", [False, True])
def test_waiting_for_our_database_is_our_delay(on, stream):
    customer = on.world.customer()
    before = on.numbers()
    lock = "SELECT 1 FROM budgets WHERE provider_key_id = '{}' FOR UPDATE; SELECT pg_sleep({})"
    held = threading.Thread(
        target=on_postgres,
        args=(on.world.database, lock.format(customer.provider_key, HOLD_SECONDS * 2)),
    )
    held.start()
    waiting = "SELECT count(*) AS n FROM pg_stat_activity WHERE query LIKE '%pg_sleep%'"
    waiting += " AND wait_event = 'PgSleep' AND datname = current_database()"
    deadline = time.monotonic() + 5
    while not query(on.world.database, waiting)["n"]:
        assert time.monotonic() < deadline
    body = {"model": "openai/m", "messages": HELLO, "stream": stream}
    assert post(on.world, customer.gateway_key, body).status_code == 200
    held.join()
    changed = on.change(before)
    assert changed[f"{RESERVE}_sum"] > HOLD_SECONDS
    assert changed[f"{ADDED}_sum"] > changed[f"{RESERVE}_sum"]


def test_a_refused_call_has_no_added_delay(on):
    before = on.numbers()
    post(on.world, "fake-wrong")
    assert f"{ADDED}_count" not in on.change(before)


def test_calls_that_were_charged_in_full(on):
    customer = on.world.customer()
    before = on.numbers()[FULL]
    query(
        on.world.database,
        "WITH held AS (UPDATE budgets SET reserved_nanos = 120 WHERE provider_key_id = $1 "
        "RETURNING *) INSERT INTO calls (provider_key_id, workspace_id, amount_nanos, month, "
        "gateway_key_id, provider, model, created_at) SELECT held.provider_key_id, "
        "held.workspace_id, 60, held.month, g.id, 'openai', 'm', now() - interval '16 minutes' "
        "FROM held JOIN gateway_keys g USING (workspace_id), generate_series(1, 2)",
        customer.provider_key,
    )
    assert on.world.settled(customer) == 120
    deadline = time.monotonic() + 5
    while on.numbers()[FULL] == before:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert on.numbers()[FULL] - before == 2


def names(spans: list) -> list[str]:
    return [span.name for span in sorted(spans, key=lambda span: span.start_time_unix_nano)]


def attributes(span) -> dict:
    return {each.key: each.value.string_value for each in span.attributes}


@pytest.mark.parametrize("stream", [False, True])
def test_one_call_can_be_followed_from_start_to_end(on, stream):
    customer = on.world.customer()
    add_backup(on, customer)
    theirs = "4bf92f3577b34da6a3ce929d0e0e4736"  # a trace that the caller names
    answer = httpx2.post(
        f"{on.world.url}/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {customer.gateway_key}",
            "traceparent": f"00-{theirs}-00f067aa0ba902b7-01",
        },
        json={"model": "openai/says", "messages": says(500), "stream": stream},
    )
    assert answer.headers["x-gateway-model"] == "groq/m"
    spans = on.collector.trace(lambda found: "backup" in names(found) and len(found) == 10)
    steps = ["check", "reserve", "forward", "settle"]
    assert names(spans) == ["call", *steps, "backup", *steps]
    call, backup = (next(span for span in spans if span.name == n) for n in ("call", "backup"))
    children = [span for span in spans if span.parent_span_id == backup.span_id]
    assert sorted(names(children)) == sorted(steps)
    assert backup.parent_span_id == call.span_id
    assert attributes(call) == {"cause": "none"}
    tried = [attributes(span)["provider"] for span in spans if span.name == "forward"]
    assert sorted(tried) == ["groq", "openai"]
    assert call.trace_id.hex() != theirs
    for span in spans:
        assert call.start_time_unix_nano <= span.start_time_unix_nano
        assert span.end_time_unix_nano <= call.end_time_unix_nano


def test_nothing_about_a_customer_leaves(postgres_server, app_user):
    prompt, name = "planted-prompt-text", "planted-model-name"
    with new_database(postgres_server) as database:
        with watched(database, app_user, PROVIDER_SILENCE_SECONDS=1) as on:
            customer = on.world.customer()
            add_backup(on, customer)
            query(database, "UPDATE gateway_keys SET name = 'planted-app-name'")
            hello = [{"role": "user", "content": prompt}]
            models = ("m", "bad-key", "not-json", "fails-at-once", "silent", name, PROVIDER_KEY)
            for stream in (False, True):
                for model in models:
                    body = {"model": f"openai/{model}", "messages": hello, "stream": stream}
                    post(on.world, customer.gateway_key, body)
                post(on.world, customer.gateway_key, {"model": name, "messages": hello})
                post(on.world, customer.gateway_key, {"model": "openai/says", prompt: 1})
                error = {"message": PROVIDER_KEY, "code": PROVIDER_KEY}
                echo = json.dumps({"status": 500, "error": error, "text": prompt})
                body = {"model": "openai/says", "messages": [{"role": "user", "content": echo}]}
                post(on.world, customer.gateway_key, body | {"stream": stream})
            httpx2.get(f"{on.world.url}/v1/models?key={customer.gateway_key}")
            shown = on.text()
        # The program has stopped, and sent everything before that.
        assert {"call", "backup", "settle", "record"} <= {span.name for span in on.collector.spans}
        assert not [span for span in on.collector.spans if span.events or span.status.message]
        for span in on.collector.spans:
            assert attributes(span).keys() <= {"cause", "provider"}
        shown += on.collector.raw.decode("latin-1")
        ids = [customer.workspace, customer.provider_key]
        secret = [prompt, name, "planted-app-name", PROVIDER_KEY, customer.gateway_key, "/v1/chat"]
        for each in [*secret, *map(str, ids), *(i.hex for i in ids), database.rpartition("/")[2]]:
            for shape in (each, base64.b64encode(each.encode()).decode()):
                assert shape not in shown
        for i in ids:
            assert i.bytes not in on.collector.raw


def test_a_dead_collector_and_a_taken_port_do_not_hurt_a_call(
    postgres_server, database_url, app_user
):
    """The collector takes the connection and never answers, which is worse than none."""
    with socket.create_server(("127.0.0.1", 0)) as silent:
        port = silent.getsockname()[1]
        more = {
            "LLM_GATEWAY_TRACES_URL": f"http://127.0.0.1:{port}",
            "LLM_GATEWAY_METRICS_PORT": str(port),
        }
        with running(database_url, app_user, None, **more) as world:
            customer = world.customer(cap=100 * DOLLAR)
            headers = {"Authorization": f"Bearer {customer.gateway_key}"}
            body = {"model": "openai/m", "messages": HELLO}
            with httpx2.Client(base_url=world.url, headers=headers, timeout=5) as app:

                def send(_: int) -> int:
                    return app.post("/v1/chat/completions", json=body).status_code

                with ThreadPoolExecutor(8) as together:  # 2500 steps, more than can wait
                    assert set(together.map(send, range(500))) == {200}
            began = time.monotonic()
        assert time.monotonic() - began < 6, "the program waited for the collector before it ended"


@pytest.mark.parametrize("program", ["gateway", "control"])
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
