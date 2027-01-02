"""A good version, a bad one and going back by hand, while long streams and short calls run.

    uv run python -m experiments.cluster.updates good
    uv run python -m experiments.cluster.updates bad        # a wrong decryption key
    uv run python -m experiments.cluster.updates by-hand    # a person stops a good one half-way

Two to six minutes each. 20 short calls arrive each second, on a new connection each, and a new
stream of four minutes begins every three seconds.
"""

import asyncio
import sys
import time
from contextlib import suppress

import uvloop
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from backend.shared.keys import private_key_text
from experiments.cluster.lab import (
    Load,
    check_cap,
    customers,
    gateway,
    kubectl,
    node,
    outcomes,
    own_time,
    percentiles,
    prepare,
    rollout,
    run,
    save,
    show,
)

ABORT = '{"status":{"abort":true}}'


def state() -> str:
    return (
        f"{rollout('.status.phase')}, step {rollout('.status.currentStepIndex')} of 4, "
        f"{rollout('.status.updatedReplicas')} new copies"
    )


def upgrade(*different: str) -> None:
    run(
        "helm", "upgrade", "llm-gateway", "deploy/chart", "-n", "llm-gateway", "--reuse-values",
        *different,
    )  # fmt: skip
    while rollout(".status.observedGeneration") != rollout(".metadata.generation"):
        time.sleep(0.5)


def go(what: str, clock, seen: list) -> None:
    def note(text: str) -> None:
        if not seen or seen[-1][1] != text:
            seen.append([round(clock()), text])
            print(*seen[-1], flush=True)

    def until(*phases: str) -> None:
        for _ in range(600):
            now = state()
            note(now)
            if now.split(",")[0] in phases:
                return
            time.sleep(1)
        raise TimeoutError(f"never {phases}")

    time.sleep(15)
    note("the update begins")
    if what == "bad":
        # Made here for this test. It opens nothing.
        wrong = private_key_text(X25519PrivateKey.generate())
        upgrade("--set-string", f"gateway.env.LLM_GATEWAY_DECRYPTION_KEY={wrong}")
        until("Degraded")
    else:
        upgrade("--set-string", f"gateway.env.UPDATE={int(time.time())}")
        if what == "good":
            until("Healthy")
        else:
            while rollout(".status.currentStepIndex") in ("", "0", "1"):
                note(state())
                time.sleep(1)
            note("half of the copies are new, and a person goes back")
            kubectl(
                "patch", "rollout", "gateway", "-n", "llm-gateway", "--subresource", "status",
                "--type", "merge", "-p", ABORT,
            )  # fmt: skip
            until("Degraded")
    if what != "good":  # so that the chart says the same as the cluster
        run("helm", "rollback", "llm-gateway", "-n", "llm-gateway")
        time.sleep(2)
        until("Healthy")


async def test(what: str, address: str, people: list, tight: list) -> tuple[Load, Load, list]:
    url = f"{gateway(address)}/v1/chat/completions"
    seen: list = []
    async with (
        Load(url, one_connection_each=True) as short,
        Load(url, one_connection_each=True) as streams,
    ):
        over = asyncio.Event()
        running: set = set()

        async def again(load: Load, model: str, every: float) -> None:
            number = 0
            while not over.is_set():
                who = people[number % len(people)]
                running.add(asyncio.create_task(load.call(who.gateway_key, model)))
                if number % 20 == 0:
                    running.add(
                        asyncio.create_task(load.call(tight[0].gateway_key, "openai/quick"))
                    )
                number += 1
                with suppress(TimeoutError):
                    await asyncio.wait_for(over.wait(), every)

        senders = [
            asyncio.create_task(again(short, "openai/quick", 0.05)),
            asyncio.create_task(again(streams, "openai/minutes", 3.0)),
        ]
        await asyncio.to_thread(go, what, short.clock, seen)
        await asyncio.sleep(10)
        over.set()
        await asyncio.gather(*senders)
        await asyncio.gather(*running)
    return short, streams, seen


def main() -> None:
    what = sys.argv[1]
    if rollout(".status.phase") != "Healthy":
        raise SystemExit("an update is still running, or waits for a person")
    prepare()
    address = node()
    people, tight = customers(40), customers(1, cap=1_000_000)
    short, streams, seen = uvloop.run(test(what, address, people, tight))
    time.sleep(3)
    found = {
        "test": what,
        "what_happened": seen,
        "short_calls": outcomes(short.ended),
        "short_calls_first_ms": percentiles(own_time(short.ended)),
        "streams": outcomes(streams.ended),
        "cap": check_cap(people + tight, address),
    }
    show(what, found)
    save("updates", found, [e for e in streams.ended + short.ended if e.how != "answered"])


if __name__ == "__main__":
    main()
