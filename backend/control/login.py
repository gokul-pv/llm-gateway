"""Sign in with GitHub, see who is signed in, and sign out."""

import hmac
import secrets
import time
from collections import Counter
from datetime import timedelta
from ipaddress import IPv4Address, ip_address, ip_network
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel

from backend.control.github import CALLBACK, find_person, sign_in_address
from backend.control.page import PHOTOS
from backend.control.sessions import (
    SESSION,
    SESSION_TIME,
    database,
    hash_token,
    read_cookie,
    remove_cookie,
    set_cookie,
    start_session,
)
from backend.gateway.providers import PROVIDERS

router = APIRouter()
ATTEMPT = "login"
ATTEMPT_TIME = timedelta(minutes=10)  # GitHub's code is valid for as long
# Where people land. Always the same, so a link cannot send them to another website.
AFTER_LOGIN = "/"


class Attempts:
    """Each finished sign-in makes us ask GitHub, so one address may not do that without end.

    Behind a proxy, the server must know it (uvicorn: --forwarded-allow-ips). Otherwise everybody
    has the proxy's address.
    """

    MOST, SECONDS = 10, 60

    def __init__(self) -> None:
        self.began = 0.0
        self.found: Counter[str] = Counter()

    def one_more(self, address: str) -> None:
        if time.monotonic() - self.began >= self.SECONDS:
            self.began = time.monotonic()
            self.found.clear()  # so it cannot grow without end either
        if self.found[address] >= self.MOST:
            raise HTTPException(429, "Too many sign-ins from your address. Please wait a minute.")
        self.found[address] += 1


def network(address: str) -> str:
    """One customer of an internet provider usually has a whole /64 of IPv6 addresses."""
    try:
        ip = ip_address(address)
    except ValueError:
        return address
    if isinstance(ip, IPv4Address):
        return str(ip)
    return str(ip.ipv4_mapped or ip_network((ip, 64), strict=False))


@router.get("/login/github")
async def login(request: Request) -> Response:
    settings = request.app.state.settings
    # Both stay in this browser's cookie, so an answer for another browser is refused.
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    response = RedirectResponse(sign_in_address(settings, state, verifier), 303)
    set_cookie(response, settings, ATTEMPT, f"{state}.{verifier}", ATTEMPT_TIME)
    return response


@router.get(CALLBACK)
async def callback(request: Request) -> Response:
    settings = request.app.state.settings
    asked = request.query_params
    state, _, verifier = read_cookie(request, ATTEMPT).partition(".")
    if not state or not hmac.compare_digest(state.encode(), asked.get("state", "").encode()):
        raise HTTPException(400, "This sign-in did not start in this browser. Please start again.")
    if asked.get("error") == "access_denied":
        raise HTTPException(400, "You did not allow the sign-in at GitHub.")
    if not asked.get("code"):
        raise HTTPException(400, "GitHub did not complete the sign-in. Please start again.")

    request.app.state.attempts.one_more(network(request.client.host if request.client else ""))
    person = await find_person(request.app.state.github, settings, asked["code"], verifier)
    async with database(request) as connection:
        token = await start_session(connection, person, read_cookie(request, SESSION))
    response = RedirectResponse(settings.public_url + AFTER_LOGIN, 303)
    set_cookie(response, settings, SESSION, token, SESSION_TIME)
    remove_cookie(response, settings, ATTEMPT)
    return response


class ProviderName(BaseModel):
    id: str
    name: str
    company: str  # who gets the text of a call


class Me(BaseModel):
    workspace: UUID
    login: str  # the user name at GitHub
    name: str | None
    email: str | None
    photo: str
    gateway_url: str
    providers: list[ProviderName]


@router.get("/me")
async def me(request: Request) -> Me:
    """What the web page needs before it can show anything."""
    async with database(request) as connection:
        user = await connection.fetchrow(
            "SELECT github_id, login, name, email FROM users WHERE id = $1",
            request.state.login.user,
        )
    if not user:  # deleted a moment ago
        raise HTTPException(401, "Please sign in.")
    return Me(
        workspace=request.state.login.workspace,
        login=user["login"],
        name=user["name"],
        email=user["email"],
        photo=f"{PHOTOS}{user['github_id']}?v=4&s=96",
        gateway_url=request.app.state.settings.gateway_url,
        providers=[
            ProviderName(id=id, name=each.name, company=each.company)
            for id, each in PROVIDERS.items()
        ],
    )


@router.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    async with database(request) as connection:
        await connection.execute(
            "DELETE FROM sessions WHERE token_hash = $1", hash_token(read_cookie(request, SESSION))
        )
    response = Response(status_code=204)
    remove_cookie(response, request.app.state.settings, SESSION)
    return response
