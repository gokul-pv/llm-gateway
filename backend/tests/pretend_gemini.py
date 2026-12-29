"""A pretend Gemini, only for the command that records the real one.

The first part of the address picks the behaviour. Real answers replace this one for all other
tests.
"""

import json

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

seen: list[dict] = []
SIGNATURE = "c2lnbmF0dXJl"
PROJECT = "123456789012"
CONTINUE = "Y29udGludWF0aW9u"


def part_for(body: dict) -> list[dict]:
    if "tools" not in body or len(body["contents"]) > 1:
        return [{"text": "Köln ☔"}]
    text = body["contents"][0]["parts"][0]["text"]
    cities = [city for city in ("Köln", "Bonn") if city in text]
    calls = [
        {"functionCall": {"name": "get_weather", "args": {"city": city}, "id": f"id-{city}"}}
        for city in cities
    ]
    return [calls[0] | {"thoughtSignature": SIGNATURE}, *calls[1:]]


def refusal(status: int, word: str, message: str, reason: str = "", **headers: str) -> Response:
    details = [{"reason": reason, "metadata": {"consumer": f"projects/{PROJECT}"}}]
    error = {"code": status, "message": message, "status": word, "details": details}
    return JSONResponse({"error": error}, status, headers)


async def answer(request: Request) -> Response:
    key = request.headers.get("x-goog-api-key", "")
    body = await request.json()
    seen.append({"address": str(request.url), "key": key, "body": body})
    way = request.path_params["way"]
    if way == "redirect":
        return RedirectResponse("/elsewhere", 307)
    if way == "limit" and len(seen) > 2:
        message = f"Quota exceeded for project {PROJECT}."
        return refusal(429, "RESOURCE_EXHAUSTED", message, **{"Retry-After": "30"})
    if way == "bad-key":
        return refusal(400, "INVALID_ARGUMENT", "API key not valid.", "API_KEY_INVALID")
    if way == "wrong-country":
        return refusal(400, "FAILED_PRECONDITION", "Not available in your country.")
    if way == "no-large-schema" and "$defs" in str(body):
        return refusal(400, "INVALID_ARGUMENT", "The schema is too large.")
    if way == "leak-in-body" and len(seen) > 2:
        return refusal(400, "INVALID_ARGUMENT", f"Bad key {key}")
    if way == "leak-of-a-part" and len(seen) > 2:
        return refusal(400, "INVALID_ARGUMENT", f"Bad key {key[:14]}...")
    if way == "leak-in-header" and len(seen) > 2:
        return JSONResponse({}, headers={"X-Debug": key})
    if "does-not-exist" in request.url.path:
        return refusal(404, "NOT_FOUND", "models/gemini-does-not-exist is not found")
    if len(body["contents"]) > 1:
        if "thoughtSignature" not in body["contents"][1]["parts"][0]:
            return refusal(400, "INVALID_ARGUMENT", "Function call is missing a thought_signature.")

    limit = body["generationConfig"]["maxOutputTokens"]
    said = {
        "candidates": [
            {
                "content": {"role": "model", "parts": part_for(body)},
                "finishReason": "MAX_TOKENS" if limit < 100 else "STOP",
                "continuationToken": CONTINUE,
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 99_999 if way == "costly" else 1,
            "thoughtsTokenCount": 2,
            "totalTokenCount": 3,
        },
        "responseId": "answer-id-of-this-call",
    }
    headers = {"X-RateLimit-Remaining": "4", "X-Private": "private-value"}
    if request.url.path.endswith("streamGenerateContent"):
        event = f"data: {json.dumps(said, ensure_ascii=False)}\r\n\r\n"
        return Response(event, 200, headers, "text/event-stream")
    return Response(json.dumps(said, ensure_ascii=False), 200, headers, "application/json")


async def elsewhere(request: Request) -> Response:
    seen.append({"address": str(request.url), "key": request.headers.get("x-goog-api-key", "")})
    return JSONResponse({})


async def show_seen(_: Request) -> Response:
    return JSONResponse(seen)


app = Starlette(
    routes=[
        Route("/seen", show_seen),
        Route("/elsewhere", elsewhere, methods=["POST"]),
        Route("/{way}/v1/models/{call}", answer, methods=["POST"]),
    ]
)
