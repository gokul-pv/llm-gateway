"""Send calls at a steady pace and print the timings as JSON.

Calls start on a fixed schedule, whether or not earlier ones have finished, and
each time is measured from when the call was due. Waiting for slow answers
before sending the next call would hide exactly the delays we are looking for.

The provider says how long it took itself. We subtract that from what the caller
saw, so what is left is the time spent everywhere else: network and gateway.
"""

import asyncio
import json
import re
import sys
import time

import aiohttp
import uvloop

WARM_UP_SECONDS = 0.5
PROVIDER_MS = re.compile(rb'"provider_ms": ?([0-9.]+)')


async def main(url: str, stream: bool, rate: int, seconds: float) -> None:
    body = {
        "model": "m",
        "messages": [{"role": "user", "content": "word " * 200}],
        "stream": stream,
    }
    headers = {"Authorization": "Bearer test-key"}
    first, total, failures = [], [], []
    connector = aiohttp.TCPConnector(limit=2000)
    async with aiohttp.ClientSession(connector=connector, headers=headers) as session:
        begin = time.perf_counter() + 0.1

        async def one(due: float) -> None:
            await asyncio.sleep(max(0, due - time.perf_counter()))
            try:
                async with session.post(url, json=body) as answer:
                    start = await answer.content.readany()
                    first_at = time.perf_counter()
                    data = start + await answer.content.read()
                    done_at = time.perf_counter()
                    complete = b"[DONE]" in data if stream else b'"usage"' in data
                    own = [float(ms) for ms in PROVIDER_MS.findall(data)]
                    if answer.status != 200 or not complete or not own:
                        raise ValueError(f"status {answer.status}, complete={complete}")
            except (aiohttp.ClientError, ValueError) as problem:
                failures.append(repr(problem))
                return
            if due - begin >= WARM_UP_SECONDS:
                first.append((first_at - due) * 1000 - own[0])
                total.append((done_at - due) * 1000 - own[-1])

        count = int(rate * (seconds + WARM_UP_SECONDS))
        await asyncio.gather(*(one(begin + i / rate) for i in range(count)))
    json.dump({"first": first, "total": total, "failures": failures, "sent": count}, sys.stdout)


if __name__ == "__main__":
    address, mode, per_second, duration = sys.argv[1:]
    uvloop.run(main(address, mode == "stream", int(per_second), float(duration)))
