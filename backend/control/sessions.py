"""Who is signed in. Every route needs a login, unless it is on the short list below."""

import asyncio
import contextlib
import hashlib
import logging
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

import asyncpg
from fastapi import HTTPException
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from backend.control.github import Person
from backend.shared.service import WORKSPACE
from backend.shared.settings import ControlSettings

log = logging.getLogger(__name__)

# A new public route must be added here and in the test that lists all routes.
PUBLIC = {("GET", "/health"), ("GET", "/login/github"), ("GET", "/login/github/callback")}
ONLY_READS = {"GET", "HEAD", "OPTIONS"}
SESSION = "session"
ONLY_FOR = "SELECT set_config($1, $2, true)"  # true: until the end of the transaction
SESSION_TIME = timedelta(days=1)


@dataclass(frozen=True)
class Login:
    user: UUID
    workspace: UUID


def cookie_name(settings: ControlSettings, name: str) -> str:
    """A browser accepts "__Host-" only over HTTPS and never from another subdomain."""
    return f"__Host-{name}" if settings.public_url.startswith("https://") else name


def set_cookie(
    response: Response, settings: ControlSettings, name: str, value: str, time: timedelta
) -> None:
    response.set_cookie(
        cookie_name(settings, name),
        value,
        max_age=int(time.total_seconds()),
        secure=settings.public_url.startswith("https://"),
        httponly=True,  # scripts cannot read it
        samesite="lax",  # not sent when another website sends a form or a script's request
    )


def remove_cookie(response: Response, settings: ControlSettings, name: str) -> None:
    set_cookie(response, settings, name, "", timedelta(0))


def read_cookie(request: HTTPConnection, name: str) -> str:
    """Compare the exact name, as the browser did when it accepted the cookie.

    Starlette's request.cookies also removes odd bytes such as 0xA0 around a name. Another
    subdomain could then set a cookie that the browser accepts and we take for "__Host-".
    """
    wanted = cookie_name(request.app.state.settings, name)
    for header in request.headers.getlist("cookie"):
        for pair in header.split(";"):
            found, _, value = pair.partition("=")
            if found.strip(" \t") == wanted:
                return value.strip(" \t")
    return ""


def hash_token(token: str) -> bytes:
    """A plain hash is enough: the token is 256 random bits, so nobody can guess it."""
    return hashlib.sha256(token.encode()).digest()


@contextlib.asynccontextmanager
async def database(
    request: HTTPConnection, seconds: float = 5
) -> AsyncIterator[asyncpg.Connection]:
    """One transaction, in which Postgres shows only the rows of whoever is signed in.

    Without the database nobody can be signed in, so we refuse.
    """
    login = getattr(request.state, "login", None)
    try:
        async with (
            asyncio.timeout(seconds),
            request.app.state.pool.acquire() as connection,
            connection.transaction(),
        ):
            if login:
                await connection.execute(ONLY_FOR, WORKSPACE, str(login.workspace))
            yield connection
    except HTTPException:  # our own refusal in the middle, which also undoes the change
        raise
    except Exception as problem:
        log.error("database unavailable: %s", type(problem).__name__)
        raise HTTPException(503, "The database does not answer. Please try again.") from None


async def start_session(connection: asyncpg.Connection, person: Person, old_token: str) -> str:
    """The first login also makes the user's workspace. Each one brings the profile up to date."""
    # Two first logins at the same moment wait for each other here, until the transaction ends.
    await connection.execute("SELECT pg_advisory_xact_lock($1)", person.id)
    profile = (person.id, person.login, person.name, person.email)
    user = await connection.fetchrow(
        "UPDATE users SET login = $2, name = $3, email = $4 WHERE github_id = $1 "
        "RETURNING id, workspace_id",
        *profile,
    )
    if not user:
        user = await connection.fetchrow(
            "WITH w AS (INSERT INTO workspaces DEFAULT VALUES RETURNING id) "
            "INSERT INTO users (workspace_id, github_id, login, name, email) "
            "SELECT id, $1, $2, $3, $4 FROM w "
            "RETURNING id, workspace_id",
            *profile,
        )
    # The browser forgets its old session now, so nobody could end it later.
    await connection.execute(
        "DELETE FROM sessions WHERE token_hash = $1 OR (user_id = $2 AND expires_at <= now())",
        hash_token(old_token),
        user["id"],
    )
    token = secrets.token_urlsafe(32)
    await connection.execute(
        "INSERT INTO sessions (token_hash, user_id, workspace_id, expires_at) "
        "VALUES ($1, $2, $3, now() + $4)",
        hash_token(token),
        user["id"],
        user["workspace_id"],
        SESSION_TIME,
    )
    return token


async def find_login(request: HTTPConnection) -> Login:
    if token := read_cookie(request, SESSION):
        async with database(request) as connection:
            row = await connection.fetchrow(
                "SELECT user_id, workspace_id FROM sessions "
                "WHERE token_hash = $1 AND expires_at > now()",
                hash_token(token),
            )
        if row:
            return Login(row["user_id"], row["workspace_id"])
    raise HTTPException(401, "Please sign in.")


class LoginNeeded:
    """Stands in front of every route, so a new route cannot forget the check."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":  # we have none, and the checks below are for HTTP
            return await WebSocketClose()(scope, receive, send)
        if scope["type"] == "http":
            try:
                await self.check(scope)
            except HTTPException as refusal:
                answer = JSONResponse({"detail": refusal.detail}, refusal.status_code)
                return await answer(scope, receive, send)
        await self.app(scope, receive, send)

    async def check(self, scope: Scope) -> None:
        request = HTTPConnection(scope)
        if scope["method"] not in ONLY_READS:
            # A browser always says which website sends a change, and a page cannot fake it.
            if request.headers.get("origin") != request.app.state.settings.public_url:
                raise HTTPException(403, "This change was not sent from our own page.")
        if (scope["method"], scope["path"]) not in PUBLIC:
            request.state.login = await find_login(request)
