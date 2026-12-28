"""Gateway: used by apps. It forwards calls, so it stays on plain Starlette for speed."""

from starlette.applications import Starlette
from starlette.routing import Route

from backend.shared.service import health, lifespan

app = Starlette(routes=[Route("/health", health)], lifespan=lifespan)
