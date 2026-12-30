"""A key that somebody sends, in any place of any request, never comes back.

Not in an answer, the server's own log, or the database.
"""

import base64
import re
import sys
from collections.abc import Iterator

from backend.tests.database import dump, prepare
from backend.tests.test_login import SAME, Browser, World, settings
from backend.tests.test_provider_keys import PAID, change, fresh_key, listed
from backend.tests.test_two_customers import ROUTES, things
from experiments.common.processes import clean_env, free_port, running_app, start, stop

PLANTED = "sk-planted-secret-part-of-a-key"


def wrong_bodies(body: dict) -> Iterator[object]:
    """The planted key in every field, in every kind of value, and as the name of a field."""
    yield PLANTED
    yield [PLANTED]
    yield body | {PLANTED: 1}
    yield body | {"extra": PLANTED}
    for field in body:
        yield body | {field: [PLANTED]}
        yield body | {field: {PLANTED: PLANTED}}
        if field == "key":
            yield body | {field: PLANTED + "\n"}  # almost right, so the check looks at it
        elif field != "name":  # a name may be any text, and people see it again
            yield body | {field: PLANTED}


def test_a_planted_key_never_comes_back(database_url, app_user, capfd):
    port, answers = free_port(), []
    with running_app("backend.tests.pretend_github:app") as github:
        ours = prepare(database_url, app_user)
        program = [sys.executable, "-m", "uvicorn", "backend.tests.pretend_control:app"]
        process = start(
            [*program, "--port", str(port), "--log-level", "debug"],
            port,
            clean_env(**settings(ours, github)),
        )
        try:
            world = World(database_url, ours, github, f"http://127.0.0.1:{port}")
            browser: Browser = world.browser()
            browser.sign_in("ann")
            for (method, path), body in ROUTES.items():
                if path in ("/logout", "/account/delete"):
                    continue  # they read nothing, and would end the login
                here = path.format(**things(browser, path))
                planted = re.sub(r"\{\w+\}", PLANTED, path)
                wrong = [
                    browser.http.request(method, here, headers=SAME, json=bad)
                    for bad in wrong_bodies(body or {})
                    if body
                ]
                if body:
                    broken = b'{"key": "' + PLANTED.encode()
                    wrong.append(browser.http.request(method, here, headers=SAME, content=broken))
                if planted != path:
                    wrong.append(browser.http.request(method, planted, headers=SAME, json=body))
                assert [answer.status_code for answer in wrong] == [422] * len(wrong), path
                extra = {"X-Key": PLANTED, **SAME}
                answers += [*wrong, browser.get(f"/me?key={PLANTED}", headers=extra)]
                answers.append(browser.get(f"/{PLANTED}"))

            # And in the right place, where it is accepted.
            made = fresh_key(browser, key=PLANTED)
            answers.append(browser.post("/provider-keys", json=PAID | {"key": PLANTED}))
            change(browser, made, "replace", {"key": PLANTED})
            answers.append(browser.get("/provider-keys"))
            assert listed(browser)["last_four"] == PLANTED[-4:]
            stored = dump(database_url)
        finally:
            stop(process)
    logged = "".join(capfd.readouterr())
    assert "Application startup complete" in logged  # we really see the server's log
    assert "provider_key_replaced" in stored
    shown = logged + stored + str(made) + "".join(a.text + str(a.headers) for a in answers)
    for shape in (PLANTED, PLANTED.encode().hex(), base64.b64encode(PLANTED.encode()).decode()):
        assert shape not in shown
    assert "secret-part" not in shown
