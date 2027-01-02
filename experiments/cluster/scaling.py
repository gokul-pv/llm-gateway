"""Does the autoscaler add copies under load and remove them later, without breaking a stream?

    uv run python -m experiments.cluster.scaling

About 9 minutes, because Kubernetes waits 5 minutes before it removes a copy. Short calls make the
load for two minutes. Streams of four minutes run the whole time, so some are on copies that go.
"""

import asyncio
import json
import time
from contextlib import suppress

import uvloop

from experiments.cluster.lab import (
    SPACE,
    Load,
    check_cap,
    customers,
    gateway,
    kubectl,
    node,
    outcomes,
    own_time,
    percentiles,
    pods,
    prepare,
    save,
    show,
)

LOAD_SECONDS, RATE, ALL_SECONDS = 120, 100, 540


async def watch(load: Load, seen: list[dict]) -> None:
    """Writes down each change in the number of copies."""
    while True:
        now = await asyncio.to_thread(pods)
        state = {
            "ready": sum(p["ready"] and not p["stopping"] for p in now),
            "stopping": sum(p["stopping"] for p in now),
        }
        if not seen or {k: seen[-1][k] for k in state} != state:
            seen.append({"second": round(load.clock()), **state, "open_streams": load.open_now})
            print(seen[-1], flush=True)
        await asyncio.sleep(2)


async def test(address: str, people: list, tight: list) -> tuple[Load, Load, list[dict]]:
    url = f"{gateway(address)}/v1/chat/completions"
    seen: list[dict] = []
    async with (
        Load(url, one_connection_each=True) as short,
        Load(url, one_connection_each=True) as streams,
    ):
        watching = asyncio.create_task(watch(short, seen))
        calls = [
            short.call(people[i % len(people)].gateway_key, "openai/quick", at=i / RATE)
            for i in range(LOAD_SECONDS * RATE)
        ]
        calls += [
            short.call(tight[0].gateway_key, "openai/quick", at=float(i))
            for i in range(ALL_SECONDS)
        ]
        # One new stream every two seconds, each four minutes long.
        calls += [
            streams.call(people[i % len(people)].gateway_key, "openai/minutes", at=i * 2.0)
            for i in range((ALL_SECONDS - 245) // 2)
        ]
        await asyncio.gather(*calls)
        watching.cancel()
        with suppress(asyncio.CancelledError):
            await watching
    return short, streams, seen


def main() -> None:
    prepare()
    address = node()
    people, tight = customers(50), customers(1, cap=1_000_000)
    hpa = json.loads(kubectl("get", "hpa", "gateway", "-n", SPACE, "-o", "json"))["spec"]
    short, streams, seen = uvloop.run(test(address, people, tight))
    counts = [s["ready"] for s in seen]
    found = {
        "allowed_copies": [hpa["minReplicas"], hpa["maxReplicas"]],
        "copies": seen,
        "most_ready": max(counts),
        "ready_at_the_end": counts[-1],
        "short_calls": outcomes(short.ended),
        "short_calls_first_ms": percentiles(own_time(short.ended)),
        "streams": outcomes(streams.ended),
    }
    time.sleep(2)  # the last calls are settled after their last piece
    found["cap"] = check_cap(people + tight, address)
    show("scaling", found)
    save("scaling", found, streams.ended)


if __name__ == "__main__":
    main()
