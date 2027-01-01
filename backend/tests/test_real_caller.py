"""Behind CloudFront and AWS's load balancer, sign-ins are counted for the real caller.

What the two send is taken from their documents (docs/guides/aws.md, checked 2026-12-31). Here a
test plays both: CloudFront writes the address that it saw after everything the caller sent, and the
load balancer passes this on unchanged. The program and its web server are the real ones.
"""

import sys
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from backend.control.login import Attempts
from backend.tests.database import prepare
from backend.tests.test_login import Browser, github, settings  # noqa: F401 - github is a fixture
from experiments.common.processes import clean_env, free_port, start, stop

BALANCER = "127.0.0.1/32"  # this test connects from here
SOMEWHERE_ELSE = "10.0.64.0/24,10.0.65.0/24"


@contextmanager
def running(database: str, github_url: str, trusted: str) -> Iterator[str]:
    """Started like in deploy/chart/templates/control.yaml."""
    port = free_port()
    command = [sys.executable, "-m", "uvicorn", "backend.tests.pretend_control:app"]
    command += ["--port", str(port), "--no-access-log", f"--forwarded-allow-ips={trusted}"]
    process = start(command, port, clean_env(**settings(database, github_url)))
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        stop(process)


def sign_in(url: str, header: str) -> int:
    return Browser(url, header).sign_in("ann").status_code


@pytest.fixture
def ours(database_url, app_user) -> str:
    return prepare(database_url, app_user)


def test_a_forged_address_does_not_help(ours, github):  # noqa: F811
    with running(ours, github, BALANCER) as url:
        for attempt in range(Attempts.MOST):
            # Everything before the last comma was sent by the caller.
            assert sign_in(url, f"198.51.100.{attempt}, 203.0.113.7") == 303
        for forged in ("198.51.100.99, ", "127.0.0.1, ", "10.0.64.5,10.0.64.6,", "x, ", ", ", ""):
            assert sign_in(url, f"{forged}203.0.113.7") == 429, forged
        # Somebody else is not shut out, also not by a caller who sent this address before.
        assert sign_in(url, "198.51.100.0") == 303
        assert sign_in(url, "203.0.113.7, 2001:db8:1:1::1") == 303


def test_who_goes_around_the_load_balancer_cannot_choose_an_address(ours, github):  # noqa: F811
    with running(ours, github, SOMEWHERE_ELSE) as url:
        for attempt in range(Attempts.MOST):
            assert sign_in(url, f"203.0.113.{attempt}") == 303
        assert sign_in(url, "203.0.113.99") == 429  # counted for the address of the connection


def test_if_the_load_balancer_added_an_address_everybody_would_share_it(ours, github):  # noqa: F811
    """Why deploy/terraform/edge.tf changes the load balancer's default, "append"."""
    with running(ours, github, BALANCER) as url:
        for attempt in range(Attempts.MOST):
            assert sign_in(url, f"203.0.113.{attempt}, 192.0.2.199") == 303
        assert sign_in(url, "203.0.113.99, 192.0.2.199") == 429
