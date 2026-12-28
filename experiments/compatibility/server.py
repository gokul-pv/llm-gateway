"""Serve the translated example streams the way a gateway would."""

import json
from collections.abc import Iterator
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import StreamingResponse
from starlette.routing import Route

from experiments.compatibility.translate import (
    ProviderStreamError,
    from_anthropic,
    from_gemini,
)

FIXTURES = Path(__file__).with_name("fixtures")
TRANSLATORS = {"anthropic": from_anthropic, "gemini": from_gemini}


def read_events(provider: str) -> list[dict]:
    lines = (FIXTURES / f"{provider}_tool_call.sse").read_text(encoding="utf-8").splitlines()
    return [json.loads(line[6:]) for line in lines if line.startswith("data: ")]


async def completions(request: Request) -> StreamingResponse:
    model = (await request.json())["model"]
    provider, cut_short, _ = model.partition("-cut-short")
    events = read_events(provider)
    if cut_short:
        events = events[: len(events) // 2]

    def body() -> Iterator[str]:
        try:
            for chunk in TRANSLATORS[provider](events, model=provider):
                yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
        except ProviderStreamError as problem:
            error = {"message": str(problem), "type": "provider_error", "code": None}
            yield f"data: {json.dumps({'error': error})}\n\n"
            return  # no [DONE]: the answer is not complete
        yield "data: [DONE]\n\n"

    return StreamingResponse(body(), media_type="text/event-stream")


app = Starlette(routes=[Route("/v1/chat/completions", completions, methods=["POST"])])
