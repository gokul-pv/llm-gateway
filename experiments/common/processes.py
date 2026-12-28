"""Start and stop the local processes the experiments need.

Everything listens on 127.0.0.1 with a free port. The database is a new, empty
Postgres in a temporary folder. If you name a running server instead, we make a new
database there and never touch the existing ones.
"""

import asyncio
import contextlib
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg

ROOT = Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def clean_env(**extra: str) -> dict[str, str]:
    """Pass on only what a process needs, so real keys in the shell stay out."""
    keep = ("PATH", "HOME", "TMPDIR", "LANG", "SSL_CERT_FILE", "UV_CACHE_DIR")
    return {k: os.environ[k] for k in keep if k in os.environ} | extra


def wait_for_port(port: int, process: subprocess.Popen, seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"process stopped early with code {process.returncode}")
        with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 0.2):
            return
        time.sleep(0.05)
    raise TimeoutError(f"nothing is listening on port {port}")


def stop(process: subprocess.Popen, how: signal.Signals = signal.SIGTERM) -> None:
    if process.poll() is None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, how)
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(10)


def start(command: list[str], port: int, env: dict[str, str], cwd: Path = ROOT):
    process = subprocess.Popen(command, cwd=cwd, env=env, start_new_session=True)
    try:
        wait_for_port(port, process)
    except BaseException:
        stop(process)
        raise
    return process


def start_app(app: str, port: int, workers: int = 1, **env: str) -> subprocess.Popen:
    command = [sys.executable, "-m", "uvicorn", app, "--host", "127.0.0.1", "--port", str(port)]
    command += ["--log-level", "warning", "--no-access-log", "--workers", str(workers)]
    return start(command, port, clean_env(**env))


@contextlib.contextmanager
def running_app(app: str, workers: int = 1, **env: str) -> Iterator[str]:
    port = free_port()
    process = start_app(app, port, workers, **env)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        stop(process)


class PostgresUnavailable(RuntimeError):
    pass


def explain(output: str) -> str:
    if "shmget" in output and "No space left on device" in output:
        return (
            "the system has no free shared-memory slot (this is not about disk space). "
            "See docs/guides/setup.md"
        )
    lines = output.strip().splitlines()
    return next((line for line in lines if "FATAL" in line or "error" in line), output.strip())


def on_postgres(url: str, command: str) -> None:
    """Run one command. The tests already run an event loop, so this one gets a thread."""

    async def send() -> None:
        connection = await asyncpg.connect(url)
        try:
            await connection.execute(command)
        finally:
            await connection.close()

    with ThreadPoolExecutor(1) as thread:
        thread.submit(asyncio.run, send()).result()


def wait_for_postgres(url: str, seconds: float = 60) -> None:
    """An open port is not enough: Postgres refuses work while it is still starting."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            return on_postgres(url, "SELECT 1")
        except asyncpg.CannotConnectNowError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


@contextlib.contextmanager
def throwaway_postgres() -> Iterator[str]:
    initdb, server = shutil.which("initdb"), shutil.which("postgres")
    if not initdb or not server:
        raise PostgresUnavailable("PostgreSQL is not installed or not on the PATH")
    folder = tempfile.mkdtemp(prefix="gateway-pg-")
    port = free_port()
    env = clean_env(LC_ALL="C")
    try:
        setup = subprocess.run(
            [initdb, "-D", folder, "-U", "test", "--auth=trust", "--no-sync", "-E", "UTF8"],
            env=env,
            capture_output=True,
            text=True,
        )
        if setup.returncode:
            raise PostgresUnavailable(explain(setup.stderr))
        options = {
            "port": str(port),
            "listen_addresses": "127.0.0.1",
            "unix_socket_directories": "",
            "log_min_messages": "fatal",
        }
        command = [server, "-D", folder]
        for name, value in options.items():
            command += ["-c", f"{name}={value}"]
        process = start(command, port, env)
        url = f"postgresql://test@127.0.0.1:{port}/postgres"
        try:
            wait_for_postgres(url)
            yield url
        finally:
            stop(process, signal.SIGINT)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@contextlib.contextmanager
def new_database(server: str) -> Iterator[str]:
    """Make a new database on a running server, and remove only that one afterwards.

    The random name cannot match an existing database, and CREATE DATABASE fails if it
    ever did. Nothing else on the server is read or changed.
    """
    name = f"llm_gateway_test_{secrets.token_hex(6)}"
    on_postgres(server, f"CREATE DATABASE {name}")
    try:
        parts = urlsplit(server)
        # geturl() would drop the "//" when there is no host, as in postgresql:///postgres.
        yield f"{parts.scheme}://{parts.netloc}/{name}" + (f"?{parts.query}" if parts.query else "")
    finally:
        on_postgres(server, f"DROP DATABASE {name} WITH (FORCE)")


def get_json(url: str) -> dict:
    import json

    with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310  local address only
        return json.load(response)
