"""Every route of the control API needs a login, except the ones listed here."""

import pytest
from fastapi.routing import iter_route_contexts
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route, WebSocketRoute
from starlette.testclient import TestClient, WebSocketDisconnect
from starlette.websockets import WebSocket

from backend.control.app import app
from backend.control.sessions import LoginNeeded
from backend.shared.settings import ControlSettings
from backend.tests.test_apps import GITHUB

# Written here a second time on purpose: making a route public must change this test too.
PUBLIC = {("GET", "/health"), ("GET", "/login/github"), ("GET", "/login/github/callback")}
OURS = "http://127.0.0.1:1"
METHODS = ("GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE")


class NoDatabase:
    """Any use of it fails the test: without a cookie there is nothing to look up."""


def client(guarded: Starlette) -> TestClient:
    guarded.state.settings = ControlSettings(
        database_url=SecretStr("postgresql:///unused"),
        public_url=OURS,
        gateway_url=OURS,
        encryption_key=GITHUB["LLM_GATEWAY_ENCRYPTION_KEY"],
        github_client_id="fake-id",
        github_client_secret=SecretStr("fake-secret"),
    )
    guarded.state.pool = NoDatabase()
    # Without "with", so the app does not start and needs no real settings.
    return TestClient(guarded, headers={"Origin": OURS}, follow_redirects=False)


def all_paths(guarded: Starlette) -> set[str]:
    paths = set()
    for found in iter_route_contexts(guarded.routes):  # also looks into included routers
        # Something else with routes inside needs its own look, so an unknown kind fails here.
        kind = type(found.original_route)
        assert issubclass(kind, Route) and found.path, f"this test cannot look into {kind}"
        paths.add(found.path)
    return paths


def open_to_strangers(guarded: Starlette) -> set[tuple[str, str]]:
    """Call every path with every method, without a login."""
    strangers = client(guarded)
    return {
        (method, path)
        for path in all_paths(guarded)
        for method in METHODS
        if strangers.request(method, path).status_code != 401
    }


def test_only_the_listed_routes_are_public():
    assert {"/me", "/logout"} <= all_paths(app)  # we really found the routes
    assert open_to_strangers(app) == PUBLIC


def test_a_new_route_needs_a_login_without_doing_anything():
    async def forgotten(request: Request) -> PlainTextResponse:
        return PlainTextResponse("private")

    new = Starlette(routes=[Route("/forgotten", forgotten, methods=list(METHODS))])
    assert open_to_strangers(new) != set()  # the check itself can fail
    new = Starlette(routes=[Route("/forgotten", forgotten, methods=list(METHODS))])
    new.add_middleware(LoginNeeded)
    assert open_to_strangers(new) == set()


@pytest.mark.parametrize(
    "path", ["/", "/docs", "/openapi.json", "/health/", "//health", "/HEALTH", "/login/github/x"]
)
def test_an_unknown_or_similar_address_needs_a_login_too(path):
    assert client(app).get(OURS + path).status_code == 401


def test_websockets_are_refused():
    async def talk(socket: WebSocket) -> None:
        await socket.accept()

    new = Starlette(routes=[WebSocketRoute("/health", talk)])
    new.add_middleware(LoginNeeded)
    with pytest.raises(WebSocketDisconnect), client(new).websocket_connect("/health"):
        pass
