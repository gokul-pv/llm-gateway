"""Ask GitHub who someone is. The one scope lets us read email addresses, and nothing else.

The web application flow: https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps
PKCE ties the code to the browser that started: https://www.rfc-editor.org/rfc/rfc7636
"""

import base64
import hashlib
import logging
from typing import Annotated
from urllib.parse import urlencode

import httpx2
from fastapi import HTTPException
from pydantic import BaseModel, Field, SecretStr, TypeAdapter, ValidationError

from backend.shared.settings import ControlSettings

log = logging.getLogger(__name__)

# The only addresses of GitHub that we use. They never come from a caller or a setting.
AUTHORIZE = "https://github.com/login/oauth/authorize"
TOKEN = "https://github.com/login/oauth/access_token"  # noqa: S105  an address, not a secret
USER = "https://api.github.com/user"
EMAILS = "https://api.github.com/user/emails"
SCOPE = "user:email"  # read only: https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps
CALLBACK = "/login/github/callback"

FOR_THE_USER = {
    "bad_verification_code": "This sign-in was already used or is too old. Please start again.",
    "unverified_user_email": "Please verify your email address at GitHub first.",
}
OUR_MISTAKE = {"incorrect_client_credentials", "redirect_uri_mismatch"}


class TokenAnswer(BaseModel):
    """GitHub reports an error in the same place, also with status 200."""

    access_token: SecretStr | None = None
    error: str | None = None


class Email(BaseModel):
    email: str
    primary: bool
    verified: bool


EMAIL_LIST = TypeAdapter(list[Email])


class Person(BaseModel):
    id: Annotated[int, Field(strict=True, gt=0, lt=2**63)]
    login: Annotated[str, Field(min_length=1)]
    name: str | None = None
    # GitHub's first answer has only the public address, if any. We replace it, see find_email.
    email: str | None = None


def sign_in_address(settings: ControlSettings, state: str, verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    values = {
        "client_id": settings.github_client_id,
        "redirect_uri": settings.public_url + CALLBACK,
        "scope": SCOPE,
        "state": state,
        "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
        "code_challenge_method": "S256",
    }
    return f"{AUTHORIZE}?{urlencode(values)}"


async def ask(client: httpx2.AsyncClient, address: str, token: str) -> httpx2.Response:
    return await client.get(
        address,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2026-03-10",
        },
    )


async def find_email(client: httpx2.AsyncClient, token: str) -> str | None:
    """People may refuse this at GitHub. It is only shown, so the sign-in goes on without it."""
    try:
        answer = await ask(client, EMAILS, token)
        if answer.status_code == 200:
            found = EMAIL_LIST.validate_json(answer.content)
            return next((each.email for each in found if each.primary and each.verified), None)
        log.warning("GitHub did not tell the email address, status %s", answer.status_code)
    except (httpx2.HTTPError, ValidationError) as problem:
        log.warning("asking GitHub for the email address failed: %s", type(problem).__name__)
    return None


async def find_person(
    client: httpx2.AsyncClient, settings: ControlSettings, code: str, verifier: str
) -> Person:
    """GitHub's token lives only inside this function. We never store it."""
    try:
        answer = await client.post(
            TOKEN,
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret.get_secret_value(),
                "code": code,
                "redirect_uri": settings.public_url + CALLBACK,
                "code_verifier": verifier,
            },
        )
        found = TokenAnswer.model_validate_json(answer.content)
        if found.error in FOR_THE_USER:
            raise HTTPException(400, FOR_THE_USER[found.error])
        if found.error in OUR_MISTAKE:
            log.error("GitHub refuses our settings: %s", found.error)
        if found.access_token:
            token = found.access_token.get_secret_value()
            answer = await ask(client, USER, token)
            if answer.status_code == 200:
                person = Person.model_validate_json(answer.content)
                return person.model_copy(update={"email": await find_email(client, token)})
        log.warning("GitHub did not say who signed in, status %s", answer.status_code)
    except (httpx2.HTTPError, ValidationError) as problem:
        # Only the type: the text can contain the code or the token.
        log.warning("asking GitHub failed: %s", type(problem).__name__)
    raise HTTPException(502, "GitHub could not confirm who you are. Please try again later.")
