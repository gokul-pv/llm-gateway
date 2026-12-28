"""Start a copy of glc with its Groq provider pointed at the fake provider.

This runs inside glc's own environment, not ours. The only change is the
provider address, plus glc's requests-per-minute numbers when RAISE_LIMITS=1:
those protect against going too fast, and here we test spending.
"""

import contextlib
import os
import sys

sys.path.insert(0, os.environ["GLC_COPY"])

import uvicorn  # noqa: E402
from glc.main import app  # noqa: E402
from glc.routing import core  # noqa: E402

if os.environ.get("RAISE_LIMITS") == "1":
    core.LIMITS["groq"].update(rpm=10**6, rpd=10**6, tpm=10**9, cooldown=0)

original = app.router.lifespan_context


@contextlib.asynccontextmanager
async def lifespan(application):
    async with original(application) as state:
        application.state.providers["groq"].base_url = os.environ["PROVIDER_URL"] + "/v1"
        yield state


app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["PORT"]), log_level="warning")
