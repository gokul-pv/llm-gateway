"""The smallest useful gateway, in several versions, to compare their delay.

Each version checks the caller's key, reads the JSON and forwards the call. The
first part of the path picks the version, for example /shared/v1/chat/completions.
"""

import contextlib
import hashlib
import json
import os
import time

import aiohttp
import httpx2
from openai import AsyncOpenAI
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

URL = os.environ["PROVIDER_URL"] + "/v1/chat/completions"
KEY_HASHES = {hashlib.sha256(b"test-key").hexdigest()}
JSON, SSE = "application/json", "text/event-stream"
LIMITS = httpx2.Limits(max_connections=1000, max_keepalive_connections=1000)


async def forward(client: httpx2.AsyncClient, body: dict, close=False, change=False):
    request = client.build_request("POST", URL, json=body)
    answer = await client.send(request, stream=True)

    async def relay():
        try:
            if not change:
                async for part in answer.aiter_raw():
                    yield part
                return
            # What a translated provider costs us: decode and encode every event.
            async for line in answer.aiter_lines():
                if line.startswith("data: {"):
                    yield f"data: {json.dumps(json.loads(line[6:]))}\n\n"
                elif line:
                    yield line + "\n\n"
        finally:
            await answer.aclose()
            if close:
                await client.aclose()

    if body.get("stream"):
        return StreamingResponse(relay(), answer.status_code, media_type=SSE)
    content = await answer.aread()
    if close:
        await client.aclose()
    return Response(content, answer.status_code, media_type=JSON)


async def shared(state, body):
    return await forward(state.http, body)


async def shared_change_events(state, body):
    return await forward(state.http, body, change=True)


async def new_client_each_call(state, body):
    return await forward(httpx2.AsyncClient(timeout=60), body, close=True)


async def aiohttp_shared(state, body):
    answer = await state.aiohttp.post(URL, json=body)
    if not body.get("stream"):
        async with answer:
            return Response(await answer.read(), answer.status, media_type=JSON)

    async def relay():
        async with answer:
            async for part in answer.content.iter_any():
                yield part

    return StreamingResponse(relay(), answer.status, media_type=SSE)


async def openai_library(state, body):
    if not body.get("stream"):
        answer = await state.openai.chat.completions.create(**body)
        return Response(answer.model_dump_json(exclude_unset=True), media_type=JSON)
    events = await state.openai.chat.completions.create(**body)

    async def relay():
        async for event in events:
            yield f"data: {event.model_dump_json(exclude_unset=True)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(relay(), media_type=SSE)


VERSIONS = {
    f.__name__: f
    for f in (shared, shared_change_events, new_client_each_call, aiohttp_shared, openai_library)
}


async def completions(request: Request) -> Response:
    key = request.headers.get("authorization", "").removeprefix("Bearer ")
    if hashlib.sha256(key.encode()).hexdigest() not in KEY_HASHES:
        return JSONResponse({"error": {"message": "Unknown key"}}, 401)
    body = json.loads(await request.body())
    return await VERSIONS[request.path_params["version"]](request.app.state, body)


async def cpu(_: Request) -> Response:
    return JSONResponse({"seconds": time.process_time()})


@contextlib.asynccontextmanager
async def lifespan(app: Starlette):
    connector = aiohttp.TCPConnector(limit=1000)
    async with (
        httpx2.AsyncClient(timeout=60, limits=LIMITS) as app.state.http,
        aiohttp.ClientSession(connector=connector) as app.state.aiohttp,
        AsyncOpenAI(
            api_key="fake",
            base_url=os.environ["PROVIDER_URL"] + "/v1",
            max_retries=0,
            http_client=httpx2.AsyncClient(timeout=60, limits=LIMITS),
        ) as app.state.openai,
    ):
        yield


app = Starlette(
    routes=[
        Route("/{version}/v1/chat/completions", completions, methods=["POST"]),
        Route("/cpu", cpu),
    ],
    lifespan=lifespan,
)
