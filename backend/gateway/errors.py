"""Errors in OpenAI's shape, so its library raises the exception an app expects.

The library tries again by itself after 408, 409, 429 and every status from 500. A call that
can never succeed must get another status, or it is sent, and perhaps paid, several times.
"""

import logging
import traceback

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

log = logging.getLogger(__name__)


def error_body(kind: str, code: str, message: str, param: str | None = None) -> dict:
    return {"error": {"message": message, "type": kind, "param": param, "code": code}}


class Refusal(Exception):
    """Stops a call and becomes the answer. The message must never contain a key."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        param: str | None = None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.code = code
        self.headers = headers
        kind = "invalid_request_error"
        if status == 429:
            kind = "rate_limit_error"
        elif status >= 500:
            kind = "api_error"
        self.body = error_body(kind, code, message, param)

    def add(self, message: str) -> None:
        self.body["error"]["message"] += f" {message}"

    def answer(self) -> JSONResponse:
        return JSONResponse(self.body, self.status, self.headers)


def our_mistake() -> Refusal:
    return Refusal(500, "internal_error", "Something went wrong inside the gateway.")


def log_without_text(problem: Exception) -> None:
    """Where it happened, but not the error's text: that can contain a key."""
    place = "".join(traceback.format_tb(problem.__traceback__))
    log.error("unexpected %s\n%s", type(problem).__name__, place)


async def refusal_answer(_: Request, problem: Exception) -> JSONResponse:
    assert isinstance(problem, Refusal)  # noqa: S101  for the type checker
    return problem.answer()


async def routing_answer(_: Request, problem: Exception) -> JSONResponse:
    """Starlette found no route for the address, or not for this method."""
    assert isinstance(problem, HTTPException)  # noqa: S101  for the type checker
    code, message = "unknown_url", "This address does not exist. Try POST /v1/chat/completions."
    if problem.status_code == 405:
        code, message = "method_not_allowed", "This address does not accept this method."
    headers = dict(problem.headers or {})
    return Refusal(problem.status_code, code, message, headers=headers).answer()


async def mistake_answer(_: Request, __: Exception) -> JSONResponse:
    """The server logs the error itself."""
    return our_mistake().answer()
