"""The pretend GitHub. It checks what the real one documents, and can also misbehave.

A test says who signs in with the header X-Person. The person's name picks the behaviour.
"""

import base64
import hashlib
import secrets
from urllib.parse import parse_qsl, urlencode

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route

CLIENT_ID, SECRET = "fake-id", "planted-github-secret"
IDS = {"ann": 101, "ben": 102, "cat": 103, "dan": 104, "eve": 105}
NAMES = {"ann": "Ann <b>Example</b>", "ben": "Ben"}
codes: dict[str, dict[str, str]] = {}
tokens: dict[str, str] = {}
seen: list[str] = []


async def authorize(request: Request) -> Response:
    asked = dict(request.query_params)
    # Exactly these: one scope, and PKCE with the only method GitHub accepts.
    assert set(asked) == {
        "client_id",
        "redirect_uri",
        "scope",
        "state",
        "code_challenge",
        "code_challenge_method",
    }
    assert asked["client_id"] == CLIENT_ID
    assert asked["scope"] == "user:email"
    assert asked["code_challenge_method"] == "S256"
    assert len(asked["code_challenge"]) == 43
    code = "planted-code-" + secrets.token_hex(8)
    codes[code] = asked | {"person": request.headers["x-person"]}
    back = urlencode({"code": code, "state": asked["state"]})
    return RedirectResponse(f"{asked['redirect_uri']}?{back}", 302)


def refuse(error: str, secret: str) -> Response:
    """The real one sends errors with status 200. This one also repeats a secret."""
    return JSONResponse({"error": error, "error_description": f"wrong: {secret}"})


async def access_token(request: Request) -> Response:
    form = dict(parse_qsl((await request.body()).decode()))
    if form["client_id"] != CLIENT_ID or form["client_secret"] != SECRET:
        return refuse("incorrect_client_credentials", form["client_secret"])
    known = codes.pop(form["code"], None)  # a code works once
    digest = hashlib.sha256(form["code_verifier"].encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    if not known or known["code_challenge"] != challenge:
        return refuse("bad_verification_code", form["code"])
    if known["redirect_uri"] != form["redirect_uri"]:
        return refuse("redirect_uri_mismatch", form["code"])
    match known["person"]:
        case "unverified":
            return refuse("unverified_user_email", form["code"])
        case "unknown-error":
            return refuse(form["client_secret"], form["code"])
        case "redirect":
            return RedirectResponse("/elsewhere", 307)
        case "not-json":
            return PlainTextResponse(f"sorry, {form['client_secret']}", 503)
    token = "planted-token-" + secrets.token_hex(8)
    tokens[token] = known["person"]
    return JSONResponse({"access_token": token, "scope": "user:email", "token_type": "bearer"})


async def user(request: Request) -> Response:
    token = request.headers["authorization"].removeprefix("Bearer ")
    person = tokens[token]
    if person == "token-refused":
        return JSONResponse({"message": f"Bad credentials: {token}"}, 401)
    if person == "strange-id":
        return JSONResponse({"id": token})
    # The public address is not the one to show, and not everybody has a name.
    name = NAMES.get(person)
    return JSONResponse(
        {"id": IDS[person], "login": person, "name": name, "email": "planted@example.com"}
    )


async def emails(request: Request) -> Response:
    person = tokens[request.headers["authorization"].removeprefix("Bearer ")]
    if person == "dan":  # did not agree to this at GitHub
        return JSONResponse({"message": "Not Found"}, 404)
    if person == "cat":
        return PlainTextResponse("planted-nonsense")
    return JSONResponse(
        [
            {"email": "planted-second@example.com", "primary": False, "verified": True},
            {"email": f"{person}@example.com", "primary": True, "verified": person != "ben"},
        ]
    )


async def elsewhere(request: Request) -> Response:
    seen.append("elsewhere")
    return JSONResponse({})


async def show_seen(_: Request) -> Response:
    return JSONResponse(seen)


app = Starlette(
    routes=[
        Route("/login/oauth/authorize", authorize),
        Route("/login/oauth/access_token", access_token, methods=["POST"]),
        Route("/user", user),
        Route("/user/emails", emails),
        Route("/elsewhere", elsewhere, methods=["GET", "POST"]),
        Route("/seen", show_seen),
    ]
)
