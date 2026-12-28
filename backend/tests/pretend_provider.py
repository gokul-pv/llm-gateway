"""The pretend provider of the experiments, which can also misbehave.

The model's name picks the behaviour. "/seen" shows what arrived, so a test can check what
the gateway really sent.
"""

import json

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Route

from experiments.common import fake_provider

seen: list[dict] = []
TEXT = "one\u2028two"  # a rare line separator that must not split an event


def event(delta: dict, finish: str | None = None) -> str:
    return f"data: {json.dumps(fake_provider.chunk(delta, finish), ensure_ascii=False)}\n\n"


async def completions(request: Request) -> Response:
    body = await request.json()
    seen.append({"authorization": request.headers.get("authorization"), "body": body})
    match body["model"]:
        case "redirect":
            return RedirectResponse("/elsewhere", 307)
        case "bad-key":
            secret = request.headers["authorization"]
            return JSONResponse({"error": {"message": f"Incorrect API key: {secret}"}}, 401)
        case "error-in-200":
            error = {"error": {"message": f"Bad key: {request.headers['authorization']}"}}
            if body.get("stream"):
                parts = [event({"content": "x"}), f"data: {json.dumps(error)}\n\n"]
                return StreamingResponse(iter([*parts, "data: [DONE]\n\n"]))
            return JSONResponse(error)
        case "stops-early":
            # It ends without an error and without [DONE], after a count that is too low.
            usage = {"prompt_tokens": 1, "completion_tokens": 1}
            low = json.dumps(fake_provider.chunk({"content": "x"}) | {"usage": usage})
            return StreamingResponse(iter([event({"content": "half"}), f"data: {low}\n\n"]))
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


async def elsewhere(request: Request) -> Response:
    seen.append({"path": "elsewhere"})
    return JSONResponse({})


async def show_seen(_: Request) -> Response:
    return JSONResponse(seen)


app = Starlette(
    routes=[
        Route("/v1/chat/completions", completions, methods=["POST"]),
        Route("/elsewhere", elsewhere, methods=["POST"]),
        Route("/bill", fake_provider.show_bill),
        Route("/seen", show_seen),
    ]
)
