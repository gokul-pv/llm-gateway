"""The pretend provider of the cluster tests. It keeps its own bill for each key it is called with.

It bills the whole answer as soon as it accepts a call, also if nobody reads it: the worst case. The
model's name says how it behaves, see MODELS. It reports how long it took itself ("provider_ms"), so
that its own wobble can be subtracted. One plain ASGI program, because it must not be what breaks.
"""

import asyncio
import contextlib
import json
import time
from collections import defaultdict

# Nano-dollars for each token: $0.15 per million in, $0.75 per million out.
INPUT_NANOS, OUTPUT_NANOS = 150, 750
# model: seconds until the first piece, pieces, seconds between them, what happens after the pieces
MODELS = {
    "quick": (0.05, 20, 0.005, "done"),
    "long": (0.5, 45, 1.0, "done"),
    "minutes": (0.5, 240, 1.0, "done"),
    "slow": (20.0, 20, 2.0, "done"),
    "silent": (0.5, 3, 1.0, "silence"),
    "never": (1000.0, 1, 0.0, "done"),
    "cut": (0.5, 5, 1.0, "cut"),
    "down": (0.0, 0, 0.0, "503"),
}
bills: dict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "nanos": 0})
now_open = 0


async def answer(send, status: int, body: bytes, kind: bytes = b"application/json") -> None:
    await send(
        {"type": "http.response.start", "status": status, "headers": [(b"content-type", kind)]}
    )
    await send({"type": "http.response.body", "body": body})


async def complete(scope, receive, send) -> None:
    began = time.perf_counter()
    data = b""
    while True:
        message = await receive()
        data += message.get("body", b"")
        if not message.get("more_body"):
            break
    asked = json.loads(data)
    wait, pieces, gap, end = MODELS[asked["model"]]
    if end == "503":  # says clearly that it did nothing, so it bills nothing
        return await answer(send, 503, b'{"error": {"message": "overloaded"}}')
    words = sum(len(str(m["content"])) for m in asked["messages"]) // 4
    tokens = min(1000, asked.get("max_completion_tokens") or asked.get("max_tokens") or 1000)
    key = dict(scope["headers"])[b"authorization"].decode().removeprefix("Bearer ")
    bills[key]["calls"] += 1
    bills[key]["nanos"] += words * INPUT_NANOS + tokens * OUTPUT_NANOS
    usage = json.dumps(
        {"prompt_tokens": words, "completion_tokens": tokens, "total_tokens": words + tokens}
    )

    def piece(delta: str, finish: str) -> bytes:
        took = (time.perf_counter() - began) * 1000
        return (
            '{"id":"chatcmpl-fake","object":"chat.completion.chunk","created":1,"model":"fake",'
            f'"choices":[{{"index":0,"delta":{delta},"finish_reason":{finish}}}],"provider_ms":{took:.3f}}}'
        ).encode()

    if not asked.get("stream"):
        await asyncio.sleep(wait)
        took = (time.perf_counter() - began) * 1000
        message = '{"role":"assistant","content":"hello"}'
        whole = (
            '{"id":"chatcmpl-fake","object":"chat.completion","created":1,"model":"fake","choices":'
            f'[{{"index":0,"message":{message},"finish_reason":"stop"}}],"usage":{usage},"provider_ms":{took:.3f}}}'
        )
        return await answer(send, 200, whole.encode())

    async def say(data: bytes) -> None:
        await send(
            {"type": "http.response.body", "body": b"data: " + data + b"\n\n", "more_body": True}
        )

    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/event-stream")],
        }
    )
    for number in range(pieces):
        await asyncio.sleep(gap if number else wait)
        await say(piece('{"content":"hello "}', "null"))
    if end == "silence":
        await asyncio.sleep(1000)
    if end == "cut":
        raise ConnectionError("cut on purpose")  # the server closes the connection without an end
    await say(piece("{}", '"stop"'))
    await say(
        b'{"id":"chatcmpl-fake","object":"chat.completion.chunk","created":1,"model":"fake","choices":[],"usage":'
        + usage.encode()
        + b"}"
    )
    await say(b"[DONE]")
    await send({"type": "http.response.body", "body": b""})


async def app(scope, receive, send) -> None:
    global now_open
    if scope["type"] != "http":
        raise RuntimeError("only http")
    if scope["path"] == "/bills":
        return await answer(send, 200, json.dumps({"bills": bills, "open": now_open}).encode())
    now_open += 1
    work = asyncio.ensure_future(complete(scope, receive, send))
    try:
        await work
    finally:
        now_open -= 1
        with contextlib.suppress(Exception):
            work.cancel()
