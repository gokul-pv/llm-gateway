"""The files of the web page, and the headers on every answer of the control API."""

import pytest
from starlette.testclient import TestClient

from backend.control.app import app
from backend.control.page import FOR_EVER, HEADERS, read_page
from backend.gateway.providers import PROVIDERS
from backend.tests.test_login import GATEWAY, Browser, github, world  # noqa: F401  fixtures
from backend.tests.test_routes import client

HTML = {"Accept": "text/html,application/xhtml+xml"}


@pytest.fixture
def page(tmp_path, monkeypatch) -> TestClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<p>our page</p>")
    (dist / "assets" / "a-1234.js").write_text("run()")
    (tmp_path / "private.txt").write_text("not for you")
    monkeypatch.setattr(app.state, "page", read_page(dist), raising=False)
    return client(app)


def test_the_page_needs_no_login_and_nothing_else_is_there(page):
    start, script = page.get("/"), page.get("/assets/a-1234.js")
    assert (start.status_code, start.text) == (200, "<p>our page</p>")
    assert start.headers["cache-control"] == "no-cache"
    assert (script.text, script.headers["cache-control"]) == ("run()", FOR_EVER)
    assert script.headers["content-type"].startswith("text/javascript")
    for other in ("/index.html", "/assets/", "/assets/../../private.txt", "/%2e%2e/private.txt"):
        answer = page.get(other)
        assert (answer.status_code, "not for you" in answer.text) == (401, False), other
    assert page.post("/").status_code == 401  # only for reading


def test_every_answer_has_the_headers(page):
    for path in ("/", "/assets/a-1234.js", "/me", "/nothing", "/login/github"):
        headers = page.get(path).headers
        assert headers.items() >= {k.lower(): v for k, v in HEADERS.items()}.items(), path
    assert page.get("/me").headers["cache-control"] == "no-store"
    policy = HEADERS["Content-Security-Policy"]
    assert "unsafe" not in policy
    assert "font-src 'self'" in policy.split("; ")  # our own files, and no other website
    # The photos of GitHub are the only thing from another website.
    assert "img-src 'self' https://avatars.githubusercontent.com/u/" in policy.split("; ")
    assert policy.count("https:") == 1
    assert policy.startswith("default-src 'none';")


def test_after_the_login_comes_the_page(world):  # noqa: F811
    browser = world.browser()
    assert browser.sign_in("ann").headers["location"].endswith("/")
    found = browser.me().json()
    assert found["gateway_url"] == GATEWAY
    assert [each["id"] for each in found["providers"]] == list(PROVIDERS)
    assert all(each["name"] and each["company"] for each in found["providers"])


def test_a_problem_with_the_login_is_a_page_for_people(world):  # noqa: F811
    browser: Browser = world.browser()
    path = "/login/github/callback?code=x&state=<script>"
    shown = browser.get(path, headers=HTML)
    assert (shown.status_code, shown.headers["content-type"]) == (400, "text/html; charset=utf-8")
    assert "Please start again" in shown.text
    assert "<script>" not in shown.text
    assert browser.get(path).json()["detail"].endswith("Please start again.")
