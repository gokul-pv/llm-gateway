"""The pretend provider of the experiments, which can also misbehave.

The model's name picks the behaviour. "/seen" shows what arrived, so a test can check what
the gateway really sent.
"""

import asyncio
import json
from collections.abc import AsyncIterator

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Route

from backend.tests.record import files_of
from experiments.common import fake_provider

seen: list[dict] = []
TEXT = "one\u2028two"  # a rare line separator that must not split an event


def event(delta: dict, finish: str | None = None) -> str:
    return f"data: {json.dumps(fake_provider.chunk(delta, finish), ensure_ascii=False)}\n\n"


async def completions(request: Request) -> Response:
    body = await request.json()
    seen.append(
        {
            "address": request.url.path,
            "authorization": request.headers.get("authorization"),
            "body": body,
        }
    )
    match body["model"]:
        case name if name.startswith("recorded/"):
            return replay(name.removeprefix("recorded/"), request.path_params["provider"])
        case name if "sk-" in name:  # a key in the wrong place is not the name of a model
            return JSONResponse({"error": {"message": f"no model {name}"}}, 404)
        case "redirect":
            return RedirectResponse("/elsewhere", 307)
        case "bad-key":
            secret = request.headers["authorization"]
            return JSONResponse({"error": {"message": f"Incorrect API key: {secret}"}}, 401)
        case "says":
            # The message holds the refusal that the test wants, as JSON.
            wanted = json.loads(body["messages"][0]["content"])
            secret = f"provider's own words {request.headers['authorization']}"
            error = {"message": secret, **wanted.get("error", {})}
            text = wanted.get("body", json.dumps({"error": error}))
            headers = {"Location": "/elsewhere", "X-Secret": secret, **wanted.get("headers", {})}
            return Response(text, wanted["status"], headers)
        case "silent":
            # Longer than the limit in test_limits.py.
            if not body.get("stream"):
                await asyncio.sleep(3)
                return JSONResponse({"choices": []})

            async def half() -> AsyncIterator[str]:
                yield event({"content": "half"})
                await asyncio.sleep(3)

            return StreamingResponse(half())
        case "pause":

            async def two() -> AsyncIterator[str]:
                yield event({"content": "one"})
                await asyncio.sleep(0.7)
                yield event({"content": "two"})
                yield "data: [DONE]\n\n"

            return StreamingResponse(two())
        case "flood":
            # Far more than the buffers between here and the app can hold.
            many = [event({"content": "x" * 60_000})] * 500
            return StreamingResponse(iter([*many, "data: [DONE]\n\n"]))
        case "not-json" | "odd-error" | "other-shape":
            key = request.headers["authorization"]
            text = f"Bad key: {key}"
            if body["model"] == "odd-error":  # with numbers that we cannot read either
                text = json.dumps({"error": {"message": text}, "usage": {"prompt_tokens": "?"}})
            if body["model"] == "other-shape":
                text = json.dumps({"message": text})
            if body.get("stream"):
                return StreamingResponse(iter([event({"content": "x"}), f"data: {text}\n\n"]))
            return Response(text)
        case "error-in-200" | "error-in-choice":
            error = {"error": {"message": f"Bad key: {request.headers['authorization']}"}}
            if body["model"] == "error-in-choice":  # as OpenRouter describes it
                cut = {"index": 0, "message": {"role": "assistant", "content": "x"}}
                error = {"choices": [cut | {"finish_reason": "error"} | error]}
            if body.get("stream"):
                parts = [event({"content": "x"}), f"data: {json.dumps(error)}\n\n"]
                return StreamingResponse(iter([*parts, "data: [DONE]\n\n"]))
            return JSONResponse(error)
        case "stops-early":
            # It ends without an error and without [DONE], after a count that is too low.
            usage = {"prompt_tokens": 1, "completion_tokens": 1}
            low = json.dumps(fake_provider.chunk({"content": "x"}) | {"usage": usage})
            return StreamingResponse(iter([event({"content": "half"}), f"data: {low}\n\n"]))
        case "fails-at-once" | "says-nothing":
            bad = json.dumps({"error": {"message": request.headers["authorization"]}})
            parts = [f"data: {bad}\n\n"] if body["model"] == "fails-at-once" else [": hi\n\n"]
            return StreamingResponse(iter(parts))
        case "empty-start":
            parts = ["data:\n\n", event({"content": "one"}), "data: [DONE]\n\n"]
            return StreamingResponse(iter(parts))
        case "slow-start":

            async def late() -> AsyncIterator[str]:
                await asyncio.sleep(0.7)
                yield event({"content": "one"})
                yield "data: [DONE]\n\n"

            return StreamingResponse(late())
        case "rare-text":
            return StreamingResponse(iter([event({"content": TEXT}), "data: [DONE]\n\n"]))
        case "full-message":
            # The real API also sends these empty fields.
            message: dict = {
                "role": "assistant",
                "content": "hi",
                "refusal": None,
                "annotations": [],
            }
            message |= {"audio": None, "function_call": None, "tool_calls": None}
            choice = {"index": 0, "message": message, "finish_reason": "stop"}
            return JSONResponse(fake_provider.chunk({}) | {"choices": [choice]})
        case "false-count":
            usage = {"prompt_tokens": -5, "completion_tokens": -5}
            return JSONResponse({"choices": [], "usage": usage})
    return await fake_provider.completions(request)


def replay(name: str, provider: str) -> Response:
    info, body = files_of(name, provider)
    about, data = json.loads(info.read_bytes()), body.read_bytes()
    # In small parts, which also cut through the middle of letters and lines.
    parts = iter([data[at : at + 50] for at in range(0, len(data), 50)])
    return StreamingResponse(parts, about["status"], about["headers"])


async def gemini(request: Request) -> Response:
    """Replays a recorded answer. The model's name says which one."""
    address = f"{request.url.path}?{request.url.query}"
    seen.append(
        {"address": address, "headers": dict(request.headers), "body": await request.json()}
    )
    model = request.path_params["call"].partition(":")[0]
    if model == "says":
        # An answer that we could not record. The message holds it, as JSON.
        wanted = json.loads(seen[-1]["body"]["contents"][0]["parts"][0]["text"])
        return Response(wanted.get("body", ""), wanted["status"])
    if not files_of(model)[0].exists():
        error = {"code": 404, "message": f"models/{model} is not found", "status": "NOT_FOUND"}
        return JSONResponse({"error": error}, 404)
    return replay(model, "gemini")


async def elsewhere(request: Request) -> Response:
    seen.append({"path": "elsewhere"})
    return JSONResponse({})


async def show_seen(_: Request) -> Response:
    return JSONResponse(seen)


app = Starlette(
    routes=[
        Route("/{provider}/v1/chat/completions", completions, methods=["POST"]),
        Route("/gemini/v1/models/{call}", gemini, methods=["POST"]),
        Route("/elsewhere", elsewhere, methods=["POST"]),
        Route("/bill", fake_provider.show_bill),
        Route("/seen", show_seen),
    ]
)
