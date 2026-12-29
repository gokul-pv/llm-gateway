"""Read what somebody sends us, without ever repeating it."""

from fastapi import HTTPException, Request
from pydantic import BaseModel, ValidationError
from starlette.requests import ClientDisconnect

BODY_LIMIT = 10_000  # bytes; anyone with a GitHub account can send us something


async def read[B: BaseModel](request: Request, kind: type[B], help_text: str) -> B:
    """Read it ourselves: FastAPI has no size limit, and repeats what was sent in its errors."""
    body = b""
    try:
        async for part in request.stream():
            body += part
            if len(body) > BODY_LIMIT:
                raise HTTPException(413, "This request is too large.")
    except ClientDisconnect:
        raise HTTPException(400, "The request ended too early.") from None
    try:
        return kind.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, help_text) from None
