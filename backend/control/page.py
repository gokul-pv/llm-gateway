"""The web page: plain files that Vite built, and the headers that protect them.

It stands in front of everything else, so the page is there before somebody signs in, and every
answer of the control API gets the headers.
"""

import mimetypes
from html import escape
from pathlib import Path

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

FOLDER = Path(__file__).parents[2] / "frontend" / "dist"

# Where GitHub keeps the photo of each account, by its number. The policy allows nothing else there.
PHOTOS = "https://avatars.githubusercontent.com/u/"

# Only our own files, and nothing written into the page itself: a planted script does not run, and
# it could not send a key anywhere else. The one exception is the photo of who is signed in. Only
# GitHub sees who asks for a photo, so an attacker learns nothing from an address planted there.
# https://www.w3.org/TR/CSP3/ (checked 2026-12-29)
POLICY = "; ".join(
    [
        "default-src 'none'",
        *(f"{kind}-src 'self'" for kind in ("script", "style", "font", "connect")),
        f"img-src 'self' {PHOTOS}",
        *(f"{kind} 'none'" for kind in ("base-uri", "form-action", "frame-ancestors")),
        "require-trusted-types-for 'script'",
        "trusted-types 'none'",
    ]
)
HEADERS = {
    "Content-Security-Policy": POLICY,
    "X-Content-Type-Options": "nosniff",
    # GitHub sends its code in an address, and no other website should learn an address of ours.
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(), payment=()",
}
# The name of a file in /assets/ changes with its content.
FOR_EVER = "public, max-age=31536000, immutable"


def read_page(folder: Path = FOLDER) -> dict[str, Response]:
    """Read once at the start. So an address can never lead to another file."""
    found = {}
    for file in folder.rglob("*"):
        if file.is_file():
            address = "/" + file.relative_to(folder).as_posix()
            kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            cache = FOR_EVER if address.startswith("/assets/") else "no-cache"
            found[address] = Response(
                file.read_bytes(), media_type=kind, headers={"Cache-Control": cache}
            )
    if "/index.html" in found:
        found["/"] = found.pop("/index.html")
    return found


class Page:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    headers[name] = value
                # An answer can hold a new gateway key, so nothing on the way may keep it.
                headers.setdefault("Cache-Control", "no-store")
            await send(message)

        answer = self.app
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            answer = getattr(scope["app"].state, "page", {}).get(scope["path"], self.app)
        await answer(scope, receive, send_with_headers)


def problem_answer(request: Request, status: int, message: str) -> Response:
    """For somebody who comes back from GitHub: a page to read and not JSON."""
    if "text/html" not in request.headers.get("accept", ""):
        return JSONResponse({"detail": message}, status)
    return HTMLResponse(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width"><title>Sign-in problem</title>'
        '<link rel="stylesheet" href="/problem.css"><script src="/theme.js"></script>'
        "<main><h1>You are not signed in</h1>"
        f'<p>{escape(message)}</p><p><a href="/">Back to the start</a></p></main></html>',
        status,
    )
