"""The models an app can choose from: GET /v1/models, in OpenAI's shape."""

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from backend.gateway.forward import find_app, needs_database

# Known models of the providers with a stored key. A key marked free can also use models that are
# not on this list, because it needs no price.
MODELS = """
SELECT p.provider, p.model FROM provider_keys k JOIN current_prices p ON p.provider = k.provider
WHERE k.workspace_id = $1 AND k.encrypted_key IS NOT NULL AND p.above_tokens = 0
ORDER BY p.provider, p.model
"""


async def models(request: Request) -> Response:
    app = await find_app(request.app.state.pool, request)
    async with needs_database():
        rows = await request.app.state.pool.fetch(MODELS, app.workspace)
    # OpenAI's library expects a time. We do not know when a provider made a model.
    data = [
        {
            "id": f"{row['provider']}/{row['model']}",
            "object": "model",
            "created": 0,
            "owned_by": row["provider"],
        }
        for row in rows
    ]
    return JSONResponse({"object": "list", "data": data})
