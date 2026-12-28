"""A pretend OpenAI-compatible provider with fixed timing and its own bill.

It answers after a fixed wait, so any extra time we measure comes from the
gateway. Timers are never exact, so it also reports how long it really took
("provider_ms"), which lets us subtract its own wobble from each call.

It also keeps its own bill, so a spending cap is checked against what
the provider charged, not against what the gateway believes it spent.

It bills the whole answer as soon as it accepts a call, even if the caller
leaves early. That is the worst case. Real providers differ, and we have not
tested them.
"""

import asyncio
import json
import os
import time

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

FIRST_BYTE_S = float(os.environ.get("FAKE_FIRST_BYTE_MS", "50")) / 1000
CHUNKS = int(os.environ.get("FAKE_CHUNKS", "20"))
CHUNK_GAP_S = float(os.environ.get("FAKE_CHUNK_GAP_MS", "5")) / 1000
COMPLETION_TOKENS = int(os.environ.get("FAKE_COMPLETION_TOKENS", "1000"))

# Billionths of a dollar for each token: $0.15 per million in, $0.75 per million out.
INPUT_NANOS = 150
OUTPUT_NANOS = 750

bill = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "nanos": 0}


def charge(body: dict) -> dict:
    text = "".join(str(m.get("content", "")) for m in body["messages"])
    prompt = max(1, len(text.encode()) // 4)
    limit = body.get("max_completion_tokens") or body.get("max_tokens") or COMPLETION_TOKENS
    completion = min(COMPLETION_TOKENS, limit)
    bill["calls"] += 1
    bill["prompt_tokens"] += prompt
    bill["completion_tokens"] += completion
    bill["nanos"] += prompt * INPUT_NANOS + completion * OUTPUT_NANOS
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
    }


def chunk(delta: dict, finish: str | None = None) -> dict:
    return {
        "id": "chatcmpl-fake",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "fake",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


async def completions(request: Request) -> Response:
    began = time.perf_counter()

    def took() -> float:
        return round((time.perf_counter() - began) * 1000, 3)

    body = await request.json()
    usage = charge(body)
    if not body.get("stream"):
        await asyncio.sleep(FIRST_BYTE_S)
        message = {"role": "assistant", "content": "hello " * 50}
        return JSONResponse(
            {
                "id": "chatcmpl-fake",
                "object": "chat.completion",
                "created": 1,
                "model": body["model"],
                "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                "usage": usage,
                "provider_ms": took(),
            }
        )

    async def events():
        await asyncio.sleep(FIRST_BYTE_S)
        for i in range(CHUNKS):
            if i:
                await asyncio.sleep(CHUNK_GAP_S)
            yield f"data: {json.dumps(chunk({'content': 'hello '}) | {'provider_ms': took()})}\n\n"
        yield f"data: {json.dumps(chunk({}, 'stop') | {'provider_ms': took()})}\n\n"
        if (body.get("stream_options") or {}).get("include_usage"):
            yield f"data: {json.dumps({**chunk({}), 'choices': [], 'usage': usage})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


async def show_bill(_: Request) -> Response:
    return JSONResponse(bill)


app = Starlette(
    routes=[
        Route("/v1/chat/completions", completions, methods=["POST"]),
        Route("/bill", show_bill),
    ]
)
