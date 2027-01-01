"""How much delay does the whole gateway add, and where does it break?

    uv run python -m experiments.cluster.load delay      # 5.2, about a minute for each round
    uv run python -m experiments.cluster.load steps      # 5.3: more calls until a target breaks
    uv run python -m experiments.cluster.load one-key    # the same with one customer's key
    uv run python -m experiments.cluster.load streams    # more and more open streams

Every test ends with the check of the cap. Besides the load there is always a customer with a small
cap who asks for far more than it allows.
"""

import asyncio
import sys
import time

import uvloop

from experiments.cluster.lab import (
    Load,
    Who,
    check_cap,
    customers,
    kubectl,
    measured_processor,
    node,
    outcomes,
    own_time,
    percentiles,
    pods,
    prepare,
    save,
    show,
)

WARM_UP = 2.0
SMALL_CAP = 1_000_000  # worth about ten calls of this test


def copies() -> int:
    return sum(p["ready"] and not p["stopping"] for p in pods())


def memory() -> dict[str, int]:
    """MiB that each copy of the gateway uses now, as Kubernetes counts it."""
    names = [p["name"] for p in pods() if not p["stopping"]]
    found = {}
    for name in names:
        text = kubectl(
            "exec", "-n", "llm-gateway", name, "--", "/usr/local/bin/python3.13", "-c",
            "print(open('/sys/fs/cgroup/memory.current').read())",
        )  # fmt: skip
        found[name] = int(text) // 2**20
    return found


async def at_rate(
    url: str, people: list[Who], rate: float, seconds: float, model: str, stream: bool, direct=False
) -> Load:
    async with Load(url) as load:
        count = int(rate * (seconds + WARM_UP))
        calls = []
        for number in range(count):
            who = people[number % len(people)]
            # A key of its own: nobody here counts the direct calls, but the provider does.
            key = "fake-key-direct" if direct else who.gateway_key
            name = model if direct else f"openai/{model}"
            calls.append(load.call(key, name, stream, at=number / rate))
        await asyncio.gather(*calls)
    load.ended = [e for e in load.ended if e.due >= WARM_UP]
    return load


async def ask_too_much(url: str, tight: Who, seconds: float) -> Load:
    """Ten calls a second with a cap for about ten in all."""
    async with Load(url) as load:
        calls = [
            load.call(tight.gateway_key, "openai/quick", at=i / 10)
            for i in range(int(seconds * 10))
        ]
        await asyncio.gather(*calls)
    return load


def measure(
    address: str, people: list[Who], rate: float, seconds: float, model="quick", stream=True
) -> tuple[dict, Load]:
    url = f"http://{address}:30002/v1/chat/completions"
    tight = customers(1, cap=SMALL_CAP)
    found: dict = {"calls_per_second": rate, "customers": len(people), "copies": copies()}

    async def both():
        return await asyncio.gather(
            at_rate(url, people, rate, seconds, model, stream), ask_too_much(url, tight[0], seconds)
        )

    with measured_processor(found):
        load, refused = uvloop.run(both())
    found["memory_mib"] = list(memory().values())
    found |= {
        "how": outcomes(load.ended),
        "most_open": load.most_open,
        "first_piece_ms": percentiles(own_time(load.ended)),
        "whole_answer_ms": percentiles(own_time(load.ended, "total")),
        "small_cap": outcomes(refused.ended),
        "cap": check_cap(people + tight, address),
        "own_first_ms": [round(t, 1) for t in own_time(load.ended)],
    }
    return found, load


def delay() -> None:
    """Direct and through the gateway in turns. What the gateway adds is the difference of the same
    percentile."""
    address = node()
    people = customers(50)
    straight = f"http://{address}:30009/v1/chat/completions"
    for stream, rate in ((True, 20), (True, 50), (True, 100), (False, 50)):
        direct = uvloop.run(at_rate(straight, people, rate, 8, "quick", stream, direct=True))
        base = percentiles(own_time(direct.ended))
        found, load = measure(address, people, rate, 8, stream=stream)
        through = found["first_piece_ms"]
        found |= {
            "test": "delay",
            "stream": stream,
            "direct_ms": base,
            "added_ms": {p: round(through[p] - base[p], 2) for p in ("p50", "p95", "p99")},
        }
        show("delay", found)
        save("delay", found)


def steps(one_key: bool) -> None:
    """Each step 10 seconds. It stops when answers fail or come more than a second too late."""
    address = node()
    for rate in (25, 50, 75, 100, 125, 150, 200, 250, 300, 400):
        found, load = measure(address, customers(1 if one_key else 50), rate, 8)
        found["test"] = "one key" if one_key else "many keys"
        show("step", found)
        save("steps", found)
        good = sum(e.how == "answered" for e in load.ended)
        if good < 0.99 * len(load.ended) or found["first_piece_ms"]["p50"] > 1000:
            return
        time.sleep(2)


def streams() -> None:
    """Long streams, 45 pieces in 45 seconds, that begin over 20 seconds and then are all open."""
    address = node()
    for number in (250, 500, 750, 1000, 1500):
        found, load = measure(address, customers(50), number / 20, 18, model="long")
        found["test"] = "open streams"
        show("streams", found)
        save("streams", found)
        if sum(e.how == "answered" for e in load.ended) < 0.99 * len(load.ended):
            return


if __name__ == "__main__":
    prepare()
    what = sys.argv[1]
    {
        "delay": delay,
        "steps": lambda: steps(False),
        "one-key": lambda: steps(True),
        "streams": streams,
    }[what]()
