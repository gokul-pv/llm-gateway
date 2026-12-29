"""A key never comes back from the gateway: not in an answer, its own log, or the database.

Neither the stored key of a provider, nor one that somebody sends in the wrong place.
"""

import base64
import json
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import httpx2

from backend.gateway.providers import PROVIDERS
from backend.gateway.request import ChatRequest
from backend.shared.keys import seal_provider_key
from backend.tests.customer import PRIVATE_KEY, PROVIDER_KEY, add_customer, gateway_settings, query
from backend.tests.database import check_books, dump, prepare
from backend.tests.record import GEMINI
from backend.tests.test_first_call import DOLLAR, HELLO, MODELS
from experiments.common.processes import clean_env, free_port, running_app, start, stop

SENT = "sk-planted-secret-part-of-a-key"
LIKE_GEMINI = "AIza" + "planted" * 5  # 39 letters, so it could also be the name of a field


def odd_bodies() -> Iterator[object]:
    """The planted key in every field we know, in every kind of value, and as a field's name."""
    good = {"model": "openai/m", "messages": HELLO}
    yield SENT
    yield [SENT]
    yield good | {SENT: 1}
    yield good | {LIKE_GEMINI: 1}
    yield good | {"logit_bias": {LIKE_GEMINI: "x"}}
    yield good | {"extra": SENT}
    yield good | {"messages": [{"role": "user", "content": SENT}]}
    yield good | {"messages": [{"role": SENT, "content": "x"}]}
    yield good | {"messages": [{"role": "user", "content": [{"type": SENT, "text": SENT}]}]}
    for model in (SENT, f"{SENT}/m", f"openai/{SENT}", f"gemini/{SENT}", f"openrouter/x/{SENT}"):
        yield good | {"model": model}
    for field in ChatRequest.model_fields:
        for value in (SENT, [SENT], {SENT: SENT}, {"type": SENT}, [{"type": SENT}]):
            yield good | {field: value}


def test_a_planted_key_never_comes_back(database_url, app_user, capfd):
    port, answers = free_port(), []
    ours = prepare(database_url, app_user)
    customer = add_customer(database_url, 1000 * DOLLAR, MODELS)
    recorded = tuple(call.name for call in GEMINI)
    add_customer(database_url, DOLLAR, recorded, "gemini")  # only for the prices
    for provider in set(PROVIDERS) - {"openai"}:
        sealed = seal_provider_key(
            PRIVATE_KEY.public_key(), customer.workspace, provider, PROVIDER_KEY
        )
        query(
            database_url,
            "INSERT INTO provider_keys (workspace_id, provider, encrypted_key, free) "
            "VALUES ($1, $2, $3, true)",
            customer.workspace,
            provider,
            sealed,
        )
    with running_app("backend.tests.pretend_provider:app") as pretend:
        limits = {"PRETEND_LIMITS": json.dumps({"PROVIDER_SILENCE_SECONDS": 0.5})}
        program = [sys.executable, "-m", "uvicorn", "backend.tests.pretend_gateway:app"]
        process = start(
            [*program, "--port", str(port), "--log-level", "debug"],
            port,
            clean_env(**gateway_settings(ours, pretend) | limits),
        )
        try:
            with (
                httpx2.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as app,
                ThreadPoolExecutor(8) as together,
            ):

                def send(body: object, key: str = customer.gateway_key, **more) -> None:
                    headers = {"Authorization": f"Bearer {key}"}
                    if isinstance(body, bytes):
                        more["content"] = body
                        headers["Content-Type"] = "application/json"
                    else:
                        more["json"] = body
                    answers.append(app.post("/v1/chat/completions", headers=headers, **more))

                good = {"model": "openai/m", "messages": HELLO}
                send(good, key=SENT)
                send(b'{"model": "' + SENT.encode())
                list(together.map(send, odd_bodies()))
                for path in (f"/{SENT}", f"/v1/models?key={SENT}", f"/v1/models/{SENT}"):
                    for key in (SENT, customer.gateway_key):
                        answers.append(app.get(path, headers={"Authorization": f"Bearer {key}"}))
                # Here the pretend provider repeats the stored key, in all the ways it knows.
                echo = json.dumps(
                    {
                        "status": 400,
                        "error": {"message": PROVIDER_KEY, "code": PROVIDER_KEY},
                        "headers": {"Retry-After": PROVIDER_KEY, "X-Key": PROVIDER_KEY},
                    }
                )
                every = [
                    {"model": f"{provider}/{model}", "stream": stream}
                    | {"messages": [{"role": "user", "content": echo}]}
                    for provider in PROVIDERS
                    for model in (recorded if provider == "gemini" else MODELS)
                    for stream in (False, True)
                ]
                list(together.map(send, every))
        finally:
            stop(process)
    check_books(database_url)
    stored, logged = dump(database_url), "".join(capfd.readouterr())
    assert "Application startup complete" in logged  # we really see the server's log
    assert {answer.status_code for answer in answers} >= {200, 400, 401, 404, 424, 502}
    shown = logged + stored + "".join(a.text + str(a.headers) for a in answers)
    for key in (SENT, LIKE_GEMINI, PROVIDER_KEY):
        for shape in (key, key.encode().hex(), base64.b64encode(key.encode()).decode()):
            assert not (at := shown.find(shape) + 1), shown[max(0, at - 300) : at + 100]
