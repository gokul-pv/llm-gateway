"""The two gateways under test, behind one small interface."""

import asyncio
import contextlib
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import httpx2

from experiments.cap.ledger import open_ledger
from experiments.common.processes import (
    ROOT,
    clean_env,
    free_port,
    new_database,
    running_app,
    start,
    stop,
    throwaway_postgres,
)

PROMPT = "word " * 200
MAX_OUTPUT = 1000


@dataclass
class Target:
    name: str
    url: str
    provider_url: str
    path: str
    database_url: str = ""

    def body(self, stream: bool) -> dict:
        if self.name == "glc":
            return {
                "prompt": PROMPT,
                "provider": "groq",
                "max_tokens": MAX_OUTPUT,
                "stream": stream,
                "semantic_cache": False,
                "user": "alice",
            }
        messages = [{"role": "user", "content": PROMPT}]
        return {"model": "m", "messages": messages, "max_tokens": MAX_OUTPUT, "stream": stream}

    async def call(self, client: httpx2.AsyncClient, stream=False, leave_early=False) -> int:
        """Send one call and return its HTTP status."""
        url = self.url + self.path
        if not stream:
            return (await client.post(url, json=self.body(False))).status_code
        async with client.stream("POST", url, json=self.body(True)) as answer:
            async for _ in answer.aiter_bytes():
                if leave_early:
                    break
            return answer.status_code


@contextlib.contextmanager
def glc(provider_url: str, cap_nanos: int) -> Iterator[Target]:
    source = Path(os.environ["GLC_PATH"]).resolve()
    folder = Path(tempfile.mkdtemp(prefix="glc-copy-"))
    copy = folder / "glc"
    try:
        # Work on a copy, and never copy secrets.
        skip = shutil.ignore_patterns(".env*", ".git", ".venv", ".claude", "__pycache__")
        shutil.copytree(source, copy, ignore=skip)
        port = free_port()
        env = clean_env(
            # glc also writes to ~/.glc, so give it a temporary home folder.
            HOME=str(folder),
            GLC_COPY=str(copy),
            GLC_CONFIG_DIR=str(folder / "config"),
            GLC_GATEWAY_DB=str(folder / "gateway.sqlite"),
            GROQ_API_KEY="fake-key",
            PROVIDER_URL=provider_url,
            PORT=str(port),
            RAISE_LIMITS="1",
        )
        venv = ROOT / ".cache" / "glc-venv"
        sync = ["uv", "sync", "--frozen", "--no-dev", "--no-install-project", "--project"]
        subprocess.run(
            [*sync, str(copy)],
            check=True,
            capture_output=True,
            env=clean_env(UV_PROJECT_ENVIRONMENT=str(venv)),
        )
        script = Path(__file__).with_name("run_glc.py")
        process = start([str(venv / "bin" / "python"), str(script)], port, env, cwd=copy)
        try:
            url = f"http://127.0.0.1:{port}"
            policy = {"principal": "user:alice", "limit_usd": cap_nanos / 1e9, "period": "day"}
            httpx2.post(f"{url}/v1/budget", json=policy).raise_for_status()
            yield Target("glc", url, provider_url, "/v1/chat")
        finally:
            stop(process)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@contextlib.contextmanager
def database(kind: str) -> Iterator[str]:
    """An empty SQLite file, or an empty Postgres database.

    With POSTGRES_SERVER we make a new database on that running server. Without it
    we start a server of our own.
    """
    if kind == "sqlite":
        with tempfile.TemporaryDirectory(prefix="ledger-") as folder:
            yield f"sqlite:{folder}/ledger.sqlite"
        return
    server = os.environ.get("POSTGRES_SERVER")
    with new_database(server) if server else throwaway_postgres() as url:
        yield url


async def prepare(database_url: str, cap_nanos: int) -> None:
    async with open_ledger(database_url) as ledger:
        await ledger.create("test-key", cap_nanos)


@contextlib.contextmanager
def reserve_and_settle(kind: str, provider_url: str, cap_nanos: int) -> Iterator[Target]:
    with database(kind) as database_url:
        # The tests already run an event loop, so this one gets its own thread.
        with ThreadPoolExecutor(1) as thread:
            thread.submit(asyncio.run, prepare(database_url, cap_nanos)).result()
        env = {"PROVIDER_URL": provider_url, "DATABASE_URL": database_url}
        # Four processes, because a lock inside one process would prove nothing.
        with running_app("experiments.cap.gateway:app", workers=4, **env) as url:
            yield Target(kind, url, provider_url, "/v1/chat/completions", database_url)


@contextlib.contextmanager
def gateway(name: str, provider_url: str, cap_nanos: int) -> Iterator[Target]:
    if name == "glc":
        with glc(provider_url, cap_nanos) as target:
            yield target
    else:
        with reserve_and_settle(name, provider_url, cap_nanos) as target:
            yield target
