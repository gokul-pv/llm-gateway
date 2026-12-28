"""Errors in OpenAI's shape, so its library raises the exception an app expects."""

from starlette.requests import Request
from starlette.responses import JSONResponse


def error_body(kind: str, code: str, message: str, param: str | None = None) -> dict:
    return {"error": {"message": message, "type": kind, "param": param, "code": code}}


class Refusal(Exception):
    """Stops a call and becomes the answer. The message must never contain a key."""

    def __init__(self, status: int, code: str, message: str, param: str | None = None):
        super().__init__(message)
        self.status = status
        kind = "api_error" if status >= 500 else "invalid_request_error"
        self.body = error_body(kind, code, message, param)


async def refusal_answer(_: Request, problem: Exception) -> JSONResponse:
    assert isinstance(problem, Refusal)  # noqa: S101  for the type checker
    return JSONResponse(problem.body, problem.status)
