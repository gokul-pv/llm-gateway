"""Breaks things while streams run, and writes down what callers saw and what was charged.

    uv run python -m experiments.cluster.failures kill        # a copy of the gateway, by force
    uv run python -m experiments.cluster.failures stop        # a copy, in the normal way
    uv run python -m experiments.cluster.failures restart     # Postgres stops and starts again
    uv run python -m experiments.cluster.failures freeze      # Postgres hangs for 20 seconds
    uv run python -m experiments.cluster.failures provider    # silent, slow, cut, down; 6 minutes
    uv run python -m experiments.cluster.failures later       # 15 minutes after all of them

On AWS, and only through aws/load.sh, which breaks the thing when this program says so:

    failover        Postgres moves to its standby; 5 minutes
    machine         a machine with a gateway is gone; 5 minutes

The first four take about a minute. 40 streams of 45 seconds begin, then the failure comes. All the
time 20 short calls arrive each second, and a customer with a small cap asks for too much.
"""

import asyncio
import json
import sys
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict

import uvloop

from experiments.cluster.lab import (
    SPACE,
    Ended,
    Load,
    Who,
    check_cap,
    customers,
    gateway,
    kubectl,
    node,
    outcomes,
    pods,
    prepare,
    run,
    save,
    show,
    sql,
)
from experiments.common.processes import ROOT

SMALL_CAP = 1_000_000
REMEMBER = ROOT / ".cache" / "cluster-customers.json"  # for "later". Git ignores this folder
NODE = "llm-gateway-control-plane"
FAIL_AT = 10.0


def first_copy() -> str:
    return next(p["name"] for p in pods() if p["ready"] and not p["stopping"])


def kill() -> None:
    kubectl("delete", "pod", first_copy(), "-n", SPACE, "--force", "--grace-period=0")


def stop() -> None:
    kubectl("delete", "pod", first_copy(), "-n", SPACE, "--wait=false")


def restart() -> None:
    """Postgres ends at once, cuts off everybody, and Kubernetes starts it again."""
    kubectl("exec", "-n", "postgres", "deployment/postgres", "--", "bash", "-c", "kill -INT 1")


def freeze() -> None:
    """Its connections stay open, but nobody answers: worse than being gone."""
    listed = run("docker", "exec", NODE, "crictl", "ps", "--name", "^postgres$", "-q").split()
    run("docker", "exec", NODE, "ctr", "-n", "k8s.io", "task", "pause", listed[0])
    try:
        time.sleep(20)
    finally:
        run("docker", "exec", NODE, "ctr", "-n", "k8s.io", "task", "resume", listed[0])


def ask_for(what: str) -> Callable[[], None]:
    """Only the owner's sign-in may do it, and that is in the shell that started this program."""

    def ask() -> None:
        on = next(p["node"] for p in pods() if p["ready"] and not p["stopping"])
        print("BREAK", what, on if what == "machine" else "", flush=True)

    return ask


def remember(people: list[Who]) -> None:
    known = json.loads(REMEMBER.read_text()) if REMEMBER.exists() else []
    REMEMBER.parent.mkdir(exist_ok=True)
    REMEMBER.write_text(json.dumps(known + [asdict(who) for who in people]))


OPEN = """
SELECT count(*) AS n, coalesce(sum(amount_nanos), 0)::bigint AS held FROM calls
WHERE charged_nanos IS NULL AND workspace_id IN (
    SELECT x::uuid FROM json_array_elements_text(current_setting('lab.data')::json) x)
"""


async def during(
    address: str, people: list[Who], tight: Who, failure: Callable[[], None], seconds: int
) -> tuple[Load, dict]:
    url = f"{gateway(address)}/v1/chat/completions"
    async with Load(url, one_connection_each=True) as load:
        calls = [
            load.call(people[i % 10].gateway_key, "openai/long", at=i * 0.1) for i in range(40)
        ]
        calls += [
            load.call(people[10 + i % 10].gateway_key, "openai/quick", at=i / 20)
            for i in range(seconds * 20)
        ]
        calls += [
            load.call(tight.gateway_key, "openai/quick", at=i / 5) for i in range(seconds * 5)
        ]

        async def fail() -> dict:
            await asyncio.sleep(FAIL_AT)
            began = load.clock()
            await asyncio.to_thread(failure)
            return {"began": round(began, 1), "ended": round(load.clock(), 1)}

        *_, when = await asyncio.gather(*calls, fail())
    return load, when


def trouble(ended: list[Ended]) -> dict:
    """When short calls failed for a reason that is not the small cap."""
    bad = [e.due for e in ended if e.model.endswith("quick") and not normal(e)]
    return {"first": min(bad), "last": max(bad), "calls": len(bad)} if bad else {"calls": 0}


def normal(e: Ended) -> bool:
    return e.how == "answered" or e.how.endswith("spending_cap_reached")


def breaks(name: str, failure: Callable[[], None], seconds: int = 50) -> None:
    address = node()
    people, tight = customers(20), customers(1, cap=SMALL_CAP)
    load, when = uvloop.run(during(address, people, tight[0], failure, seconds))
    time.sleep(3)
    everybody = people + tight
    found = {
        "test": name,
        "failure": when,
        "how": outcomes(load.ended),
        "short_calls_in_trouble": trouble(load.ended),
        "not_settled": sql(OPEN, [who.workspace for who in everybody])[0],
        "cap": check_cap(everybody, address),
    }
    remember(everybody)
    show(name, found)
    save("failures", found, [e for e in load.ended if not normal(e) or e.model == "openai/long"])


async def provider_fails(address: str, people: list[Who], tight: Who) -> Load:
    url = f"{gateway(address)}/v1/chat/completions"
    plain, backed = people[:5], people[5:]
    async with Load(url, one_connection_each=True) as load:
        calls = []
        for model in ("silent", "slow", "cut", "never", "down"):
            for stream in (True, False) if model in ("never", "down") else (True,):
                calls += [
                    load.call(plain[i % 5].gateway_key, f"openai/{model}", stream, at=i * 0.2)
                    for i in range(5)
                ]
        for i in range(10):  # the same failures for customers who chose a backup
            calls.append(load.call(backed[i % 5].gateway_key, "openai/down", at=i * 0.2))
            calls.append(load.call(backed[i % 5].gateway_key, "openai/cut", at=i * 0.2))
        calls += [
            load.call(tight.gateway_key, f"openai/{m}", at=i / 2)
            for i in range(60)
            for m in ("down", "cut")
        ]
        await asyncio.gather(*calls)
    return load


CHARGED = """
SELECT model, status, backup_of IS NOT NULL AS backup, count(*) AS calls,
    count(*) FILTER (WHERE charged_nanos = amount_nanos) AS in_full,
    count(*) FILTER (WHERE charged_nanos = 0) AS for_free,
    count(*) FILTER (WHERE charged_nanos > 0 AND charged_nanos < amount_nanos) AS real_cost,
    count(*) FILTER (WHERE charged_nanos IS NULL) AS still_open
FROM calls WHERE workspace_id IN (
    SELECT x::uuid FROM json_array_elements_text(current_setting('lab.data')::json) x)
    AND amount_nanos > 0
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
"""


def provider() -> None:
    address = node()
    people = customers(5)
    people += customers(5, backups={f"openai/{m}": "groq/quick" for m in ("down", "cut")})
    tight = customers(1, cap=SMALL_CAP * 2, backups={"openai/down": "groq/quick"})
    load = uvloop.run(provider_fails(address, people, tight[0]))
    time.sleep(3)
    found = {
        "test": "provider",
        "how": outcomes(load.ended),
        "answered_by": dict(Counter(f"{e.model} by {e.by}" for e in load.ended if e.by)),
        "longest_silence_s": {
            m: max(e.longest_silence_s for e in load.ended if e.model == f"openai/{m}")
            for m in ("silent", "slow")
        },
        "charged": sql(CHARGED, [who.workspace for who in people]),
        "cap": check_cap(people + tight, address),
    }
    remember(people + tight)
    show("provider", found)
    save("failures", found, load.ended)


def later() -> None:
    """Calls that nobody finished are charged in full after 15 minutes, and not before."""
    people = [Who(**who) for who in json.loads(REMEMBER.read_text())]
    found = {
        "test": "later",
        "not_settled": sql(OPEN, [who.workspace for who in people])[0],
        "cap": check_cap(people, node()),
    }
    show("later", found)
    save("failures", found)


if __name__ == "__main__":
    what = sys.argv[1]
    if what == "later":
        later()
    elif what == "provider":
        prepare()
        provider()
    elif what in ("failover", "machine"):
        prepare()
        breaks(what, ask_for(what), seconds=270)
    else:
        prepare()
        breaks(what, {"kill": kill, "stop": stop, "restart": restart, "freeze": freeze}[what])
