"""Ann must not see or change anything of Ben's, on any route of the control API.

The test finds the routes itself. A route that nobody described here makes it fail.
"""

from collections.abc import Iterator
from uuid import uuid4

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from starlette.applications import Starlette

from backend.control.app import app
from backend.control.sessions import PUBLIC
from backend.tests.database import dump
from backend.tests.test_gateway_keys import create
from backend.tests.test_login import SAME, Browser, World, running_control
from backend.tests.test_own_prices import PRICE, set_price
from backend.tests.test_provider_keys import PAID, fresh_key, somebody_new
from backend.tests.test_routes import all_paths
from experiments.common.processes import new_database, running_app

FALLBACK = {"model": "openai/m", "backup": "groq/m"}
LIMITS = {"model": "gemini/m", "calls_a_minute": 1, "tokens_a_minute": 2, "calls_a_day": 3}
# Every route that needs a login, with what Ann sends to it. If a new route takes the id of a
# thing in its body or after a "?", put Ben's id there and check the answer in a test of its own.
ROUTES: dict[tuple[str, str], dict | None] = {
    ("GET", "/me"): None,
    ("POST", "/logout"): None,
    ("GET", "/gateway-keys"): None,
    ("POST", "/gateway-keys"): {"name": "ann's app"},
    ("POST", "/gateway-keys/{key_id}/cancel"): None,
    ("GET", "/provider-keys"): None,
    ("POST", "/provider-keys"): PAID,
    ("POST", "/provider-keys/{key_id}/replace"): {"key": "fake-key-of-ann"},
    ("POST", "/provider-keys/{key_id}/cap"): {"free": False, "cap_nanos": 5},
    ("POST", "/provider-keys/{key_id}/remove"): None,
    ("GET", "/models"): None,
    ("POST", "/own-prices"): PRICE | {"model": "model-of-ann"},
    ("POST", "/own-prices/{price_id}/remove"): None,
    ("GET", "/fallbacks"): None,
    ("POST", "/fallbacks"): FALLBACK,
    ("POST", "/fallbacks/{fallback_id}/remove"): None,
    ("GET", "/audit-log"): None,
    ("GET", "/usage"): None,
    ("GET", "/logs"): None,  # ids after the "?" are in test_logs.py
    ("GET", "/logs/models"): None,
    ("GET", "/rate-limits"): None,
    ("POST", "/own-limits"): LIMITS,
    ("POST", "/own-limits/{limits_id}/remove"): None,
    ("GET", "/metrics"): None,
    ("POST", "/account/delete"): None,
}


def private_routes(found_in: Starlette) -> set[tuple[str, str]]:
    all_paths(found_in)  # fails for a kind of route that we cannot look into
    return {
        (method, str(found.path))
        for found in iter_route_contexts(found_in.routes)
        for method in found.methods or {"any method"}
        # HEAD beside GET is the same without the answer's text; Starlette adds it by itself.
        if (method, found.path) not in PUBLIC
        and not (method == "HEAD" and "GET" in (found.methods or ()))
    }


@pytest.fixture(scope="module", params=["as it is", "without any condition"])
def world(postgres_server, app_user, request) -> Iterator[World]:
    """The second time, each query forgets to ask for one customer. Then the row rules of Postgres
    alone keep Ann and Ben apart."""
    forgets = {} if request.param == "as it is" else {"PRETEND_FORGETS": "1"}
    with (
        running_app("backend.tests.pretend_github:app") as github,
        new_database(postgres_server) as database,
        running_control(database, app_user, github, **forgets) as found,
    ):
        yield found


@pytest.fixture
def ann(world) -> Browser:
    """New each time, so nothing here is from an earlier test."""
    return somebody_new(world)


@pytest.fixture
def ben(world) -> Browser:
    browser = world.browser()
    browser.sign_in("ben")
    return browser


def things(browser: Browser, path: str) -> dict[str, str]:
    """One thing of this customer for every {name} in a path."""
    if path.startswith("/provider-keys"):
        return {"key_id": fresh_key(browser, key="fake-key-of-ben-9x7z")["id"]}
    if path in ("/models", "/own-prices") or path.startswith("/own-prices/"):
        return {"price_id": set_price(browser, "planted-model")}
    if path.startswith("/fallbacks"):
        planted = FALLBACK | {"backup": "groq/planted-model"}
        return {"fallback_id": browser.post("/fallbacks", json=planted).json()["id"]}
    if path == "/rate-limits" or path.startswith("/own-limits"):
        limits = LIMITS | {"model": "gemini/planted-model"}
        return {"limits_id": browser.post("/own-limits", json=limits).json()["id"]}
    return {"key_id": create(browser, "planted app")["id"]}


def bens_rows(world: World, ben: Browser) -> list[str]:
    workspace = ben.me().json()["workspace"]
    return sorted(row for row in dump(world.database).splitlines() if workspace in row)


def test_every_route_is_described_here():
    assert private_routes(app) == set(ROUTES)


def test_a_new_route_is_noticed():
    new = FastAPI(openapi_url=None)
    new.get("/caps/{cap_id}")(lambda cap_id: cap_id)
    assert private_routes(new) - set(ROUTES) == {("GET", "/caps/{cap_id}")}


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_ann_gets_nothing_of_bens(world, ann, ben, method, path):
    def send(ids: dict[str, str]) -> httpx2.Response:
        return ann.http.request(method, path.format(**ids), headers=SAME, json=ROUTES[method, path])

    his = things(ben, path)
    before = bens_rows(world, ben)
    (his_id,) = his.values()
    assert any(his_id in row for row in before)  # we really look at his rows

    answer = send(his)
    if "{" in path:
        unknown = send({name: str(uuid4()) for name in his})
        # Exactly the same answer, or Ann learns that Ben has such a thing.
        assert answer.status_code == unknown.status_code == 404
        assert answer.content == unknown.content
        assert send(things(ann, path)).is_success  # with her own thing the same request works
    else:
        assert answer.is_success
        for secret in (ben.me().json()["workspace"], his_id, "planted", "9x7z"):
            assert secret not in answer.text
    assert bens_rows(world, ben) == before
