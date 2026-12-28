"""A small gateway that uses the reserve-and-settle ledger. Not product code."""

import asyncio
import contextlib
import json
import os
import uuid

import httpx2
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from experiments.cap.ledger import most_it_can_cost, open_ledger

PROVIDER = os.environ["PROVIDER_URL"]
KEY_ID = "test-key"
INPUT_NANOS, OUTPUT_NANOS = 150, 750
DEFAULT_MAX_OUTPUT = 1000


def cost(usage: dict | None) -> int | None:
    if not usage:
        return None
    return usage["prompt_tokens"] * INPUT_NANOS + usage["completion_tokens"] * OUTPUT_NANOS


def refused() -> Response:
    error = {
        "message": "This call could go over the spending cap, so it was not sent.",
        "type": "insufficient_quota",
        "param": None,
        "code": "spending_cap_reached",
    }
    return JSONResponse({"error": error}, status_code=402)


async def completions(request: Request) -> Response:
    ledger = request.app.state.ledger
    client: httpx2.AsyncClient = request.app.state.client
    body = await request.json()
    # A call without an output limit has no worst case, so we always set one.
    max_output = body.get("max_completion_tokens") or body.get("max_tokens") or DEFAULT_MAX_OUTPUT
    body.pop("max_tokens", None)
    body["max_completion_tokens"] = max_output

    request_id = uuid.uuid4().hex
    amount = most_it_can_cost(body, max_output, INPUT_NANOS, OUTPUT_NANOS)
    if not await ledger.reserve(KEY_ID, request_id, amount):
        return refused()

    url = f"{PROVIDER}/v1/chat/completions"
    if not body.get("stream"):
        usage = None
        try:
            answer = await client.post(url, json=body)
            usage = answer.json().get("usage")
        finally:
            # shield: finish the bookkeeping even if this request is cancelled.
            await asyncio.shield(ledger.settle(request_id, cost(usage)))
        return Response(answer.content, answer.status_code, media_type="application/json")

    # Ask for token counts, or a streamed call would have no known cost.
    body["stream_options"] = {"include_usage": True}

    async def relay():
        usage = None
        try:
            async with client.stream("POST", url, json=body) as answer:
                async for line in answer.aiter_lines():
                    if line.startswith("data: {") and '"usage"' in line:
                        usage = json.loads(line[6:]).get("usage") or usage
                    yield line + "\n"
        finally:
            await asyncio.shield(ledger.settle(request_id, cost(usage)))

    return StreamingResponse(relay(), media_type="text/event-stream")


@contextlib.asynccontextmanager
async def lifespan(app: Starlette):
    limits = httpx2.Limits(max_connections=500, max_keepalive_connections=100)
    async with (
        open_ledger(os.environ["DATABASE_URL"]) as ledger,
        httpx2.AsyncClient(timeout=60, limits=limits) as client,
    ):
        app.state.ledger = ledger
        app.state.client = client
        yield


app = Starlette(
    routes=[Route("/v1/chat/completions", completions, methods=["POST"])], lifespan=lifespan
)
