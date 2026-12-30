"""What an app sees when a provider refuses a call.

It gets the provider's status, but never its text: that can contain a part of the key. Two
statuses change, because OpenAI's library would draw the wrong conclusion from them.
"""

import re

import httpx2
from pydantic import BaseModel, ValidationError

from backend.gateway.errors import Refusal
from backend.gateway.request import ChatRequest

# OpenAI answers 429 for these, but says that trying again does not help:
# https://developers.openai.com/api/docs/guides/error-codes (checked 2026-12-28)
CREDIT_USED_UP = (
    "insufficient_quota",
    "credit_balance_exhausted",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
)
SECONDS = re.compile(r"[0-9]{1,6}")


class Detail(BaseModel):
    type: object = None
    code: object = None
    param: object = None
    details: object = None  # only Gemini
    message: object = None  # we look for known words in it, and never show it


class Problem(BaseModel):
    error: Detail


def read_detail(content: bytes) -> Detail:
    try:
        return Problem.model_validate_json(content).error
    except ValidationError:
        return Detail()  # not in OpenAI's shape; the status alone has to do


def is_the_providers_problem(refusal: Refusal) -> bool:
    """Could another provider do better? A wrong request, a rejected key or an account without
    credit goes back to the app, because switching would hide it."""
    return refusal.code.startswith("provider_") and (refusal.status == 429 or refusal.status >= 500)


def provider_refusal(provider: str, answer: httpx2.Response, content: bytes) -> Refusal:
    status = answer.status_code
    detail = read_detail(content)
    # Gemini answers 400 for a wrong key, with the reason in the details:
    # https://aistudio.google.com/docs/api-errors?generate-content=true (checked 2026-12-29)
    if status == 401 or (status == 400 and "API_KEY_INVALID" in str(detail.details)):
        # As a 401, it would look as if the gateway key was wrong.
        message = (
            f"{provider} does not accept the provider key stored for it. "
            "The gateway key is fine. Please store another provider key."
        )
        return Refusal(424, "provider_key_rejected", message)
    used_up = detail.type in CREDIT_USED_UP or detail.code in CREDIT_USED_UP
    # 402 is the answer of OpenRouter and W&B Inference, for an account and for a limit set there.
    if status == 402 or (status == 429 and used_up):
        # As a 429, it would be tried again, and each try is charged.
        message = f"The account at {provider} has no credit left or has reached a limit set there."
        return Refusal(402, "provider_credit_used_up", message)
    if not 400 <= status < 600:
        # For example a redirect, which we never follow. The next try would end the same way.
        message = f"{provider} gave an answer we do not understand, with status {status}."
        return Refusal(424, "provider_failed", message)

    headers = {}
    if SECONDS.fullmatch(wait := answer.headers.get("retry-after", "")):
        headers["Retry-After"] = wait
    if answer.headers.get("x-should-retry") == "false":  # OpenAI's library obeys this
        headers["x-should-retry"] = "false"
    # The name comes from our own list, so it cannot be a part of a key.
    field = next((name for name in ChatRequest.model_fields if name == detail.param), None)
    about = f" It is about the field {field}." if field else ""
    message = f"{provider} refused the call with status {status}.{about}"
    # Both from recordings of OpenRouter (2026-12-30). We ask it only for sellers that support all.
    said = str(detail.message)
    if "can handle the requested parameters" in said:
        message += " Nobody who sells this model supports every field of the call."
    elif status in (404, 410) or "not a valid model" in said:  # 410: NVIDIA switched it off
        message += " It may not know this model, or the provider key may not use it."
    code = "provider_refused" if status < 500 else "provider_failed"
    return Refusal(status, code, message, param=field, headers=headers)
