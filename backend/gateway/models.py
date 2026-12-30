"""The models an app can choose from: GET /v1/models, in OpenAI's shape."""

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from backend.gateway.forward import find_app, needs_database
from backend.gateway.providers import PROVIDERS

# Known models of the providers with a stored key. A key marked free needs no price: it can use the
# ones without a price too, and models that are not on this list.
MODELS = """
SELECT DISTINCT provider, model FROM provider_keys k JOIN (
    SELECT provider, model, true AS priced FROM current_prices
    UNION SELECT provider, model, true FROM current_own_prices WHERE workspace_id = $1
    UNION SELECT provider, model, false FROM unnest($2::text[], $3::text[]) AS u (provider, model)
) known USING (provider)
WHERE k.workspace_id = $1 AND k.encrypted_key IS NOT NULL AND (known.priced OR k.free)
ORDER BY provider, model
"""
WITHOUT_PRICE = [(id, model) for id, each in PROVIDERS.items() for model in each.without_price]
COLUMNS = [list(column) for column in zip(*WITHOUT_PRICE, strict=True)]


async def models(request: Request) -> Response:
    app = await find_app(request.app.state.pool, request)
    async with needs_database():
        rows = await request.app.state.pool.fetch(MODELS, app.workspace, *COLUMNS)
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
