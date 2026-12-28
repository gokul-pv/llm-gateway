"""Control API: used by people, through the web page. It can never decrypt provider keys."""

from fastapi import FastAPI

from backend.shared.service import health, lifespan

# The built-in documentation pages are off: they would be public routes.
app = FastAPI(title="LLM gateway control API", lifespan=lifespan, openapi_url=None)
app.add_route("/health", health)
