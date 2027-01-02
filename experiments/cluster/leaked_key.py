"""Practises leaked keys: how long until a stolen one is of no use?

    uv run python -m experiments.cluster.leaked_key gateway-key
    uv run python -m experiments.cluster.leaked_key decryption-key    # the last test: see below

It follows docs/guides/leaked-keys.md. The keys are made for this test. The second one makes all
stored provider keys of the cluster unreadable, as it would on a real server.
"""

import asyncio
import base64
import json
import sys
import time

import httpx2
import uvloop
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from backend.shared.keys import private_key_text, public_key_text
from deploy.kind.first_call import app_key, must
from experiments.cluster.lab import (
    Load,
    gateway,
    kubectl,
    node,
    outcomes,
    pods,
    prepare,
    save,
    show,
)

CAP = 10**12


async def stolen_key_in_use(key: str, cancel) -> tuple[Load, float, float]:
    """A thief sends 20 calls a second and has a stream open. After five seconds we act."""
    async with Load(f"{gateway(node())}/v1/chat/completions", one_connection_each=True) as load:
        calls = [load.call(key, "openai/quick", at=i / 20) for i in range(200)]
        calls.append(load.call(key, "openai/long", at=1.0))

        async def act() -> tuple[float, float]:
            await asyncio.sleep(5)
            began = load.clock()
            await asyncio.to_thread(cancel)
            return began, load.clock()

        *_, (began, ended) = await asyncio.gather(*calls, act())
    return load, began, ended


def gateway_key() -> None:
    person, key = app_key(CAP)
    steps = {}

    def cancel() -> None:
        start = time.perf_counter()
        # The name shows which app it was. The stolen text itself is stored nowhere, only its hash.
        mine = person.get("/gateway-keys").raise_for_status().json()
        steps["find it in the list"] = round(time.perf_counter() - start, 3)
        open_one = next(k for k in mine if not k.get("cancelled_at"))
        person.post(f"/gateway-keys/{open_one['id']}/cancel").raise_for_status()
        steps["cancel it"] = round(time.perf_counter() - start, 3)

    load, began, ended = uvloop.run(stolen_key_in_use(key, cancel))
    quick = [e for e in load.ended if e.model == "openai/quick"]
    worked = [e.due for e in quick if e.how == "answered"]
    fresh = person.post("/gateway-keys", json={"name": "test 2"}).raise_for_status().json()["key"]
    body = {"model": "openai/quick", "messages": [{"role": "user", "content": "hi"}]}
    again = httpx2.post(
        f"{gateway(node())}/v1/chat/completions",
        json=body,
        headers={"Authorization": f"Bearer {fresh}"},
    )
    must(again.status_code == 200, "the new key does not work")
    found = {
        "test": "gateway-key",
        "seconds_for_each_step": steps,
        "last_call_that_worked_began_s_after_the_alarm": round(max(worked) - began, 3),
        "answer_to_the_cancel_s_after_the_alarm": round(ended - began, 3),
        "how": outcomes(load.ended),
        "new_key": again.status_code,
        "audit_log": [e["action"] for e in person.get("/audit-log").json()][:6]
        if person.get("/audit-log").status_code == 200
        else None,
    }
    show("gateway key", found)
    save("leaked-keys", found)


def put(secret: str, name: str, value: str) -> None:
    """Through standard input: a program's arguments are visible to others on the machine."""
    coded = base64.b64encode(value.encode()).decode()
    whole = json.loads(kubectl("get", "secret", secret, "-n", "llm-gateway", "-o", "json"))
    whole["data"][name] = coded
    whole["metadata"] = {"name": secret, "namespace": "llm-gateway"}
    kubectl("apply", "--server-side", "--force-conflicts", "-f", "-", text=json.dumps(whole))


def decryption_key() -> None:
    person, key = app_key(CAP)
    body = {"model": "openai/quick", "messages": [{"role": "user", "content": "hi"}]}
    headers = {"Authorization": f"Bearer {key}"}
    url = f"{gateway(node())}/v1/chat/completions"
    ask = lambda: httpx2.post(url, json=body, headers=headers, timeout=20)  # noqa: E731
    must(ask().status_code == 200, "the first call did not work")
    old = {p["name"] for p in pods()}
    steps = {}
    start = time.perf_counter()

    def done(step: str) -> None:
        steps[step] = round(time.perf_counter() - start, 1)

    pair = X25519PrivateKey.generate()
    put("llm-gateway-control", "LLM_GATEWAY_ENCRYPTION_KEY", public_key_text(pair.public_key()))
    put("llm-gateway-gateway", "LLM_GATEWAY_DECRYPTION_KEY", private_key_text(pair))
    done("a new pair is stored")
    kubectl("rollout", "restart", "deployment/control", "-n", "llm-gateway")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    kubectl(
        "patch", "rollout", "gateway", "-n", "llm-gateway", "--type", "merge",
        "-p", json.dumps({"spec": {"restartAt": now}}),
    )  # fmt: skip
    kubectl("rollout", "status", "deployment/control", "-n", "llm-gateway", "--timeout", "3m")
    done("the control API locks with the new half")
    while any(p["name"] in old and not p["stopping"] for p in pods()) or not all(
        p["ready"] or p["stopping"] for p in pods()
    ):
        must(time.perf_counter() - start < 600, "the gateway never restarted")
        time.sleep(1)
    done("no copy with the old half takes new calls")
    answer = ask()
    refusal = [answer.status_code, answer.json()["error"]["code"]]
    stored = next(k for k in person.get("/provider-keys").json() if k["provider"] == "openai")
    spent = stored["spent_nanos"]
    replaced = {"key": "fake-key-of-ann-after-the-leak"}
    person.post(f"/provider-keys/{stored['id']}/replace", json=replaced).raise_for_status()
    done("one customer has entered a new provider key")
    after = ask()
    must(after.status_code == 200, f"after the change: {after.status_code}")
    done("that customer's app works again, with its old gateway key")
    now_spent = next(k for k in person.get("/provider-keys").json() if k["provider"] == "openai")[
        "spent_nanos"
    ]
    must(now_spent >= spent > 0, "the spending was lost")
    found = {
        "test": "decryption-key",
        "seconds_since_the_alarm": steps,
        "until_the_provider_key_is_entered_again": refusal,
        "spending_kept": True,
    }
    show("decryption key", found)
    save("leaked-keys", found)


if __name__ == "__main__":
    prepare()
    {"gateway-key": gateway_key, "decryption-key": decryption_key}[sys.argv[1]]()
