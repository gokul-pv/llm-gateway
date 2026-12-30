"""The models we know, with prices if there are any, and a user's own price for any other model.

Our price always wins: a wrong price of the user's would let more through than the cap allows.
"""

import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from backend.control.audit import record
from backend.control.body import read
from backend.control.provider_keys import is_known
from backend.control.sessions import Login, database
from backend.gateway.providers import PROVIDERS

router = APIRouter()
# Somebody can paste a key into the wrong field, and we would store and show it. These are how the
# keys of our providers begin. An old W&B key has 40 hexadecimal digits and no beginning.
A_KEY = re.compile(r"(sk|gsk|nvapi|wandb)[-_]|AIza|AQ\.|[0-9a-f]{40}$")
MOST = 10**13  # ten thousand dollars for a million tokens

HELP = (
    f'Send "provider" ({", ".join(PROVIDERS)}), "model" as the provider writes it, and '
    '"input_nanos_per_million" and "output_nanos_per_million": whole numbers of nano-dollars '
    f"(billionths of a dollar) for a million tokens, from 1 to {MOST}. If the provider has several "
    "prices for input, such as for long requests, send the highest."
)

MODELS = """
SELECT provider, model, above_tokens, input_nanos_per_million, output_nanos_per_million,
    cached_nanos_per_million, written_nanos_per_million, source, NULL::uuid AS own_price
FROM current_prices
UNION ALL
SELECT provider, model, 0, input_nanos_per_million, output_nanos_per_million,
    NULL, NULL, NULL, id
FROM current_own_prices o WHERE workspace_id = $1 AND NOT EXISTS (
    SELECT 1 FROM current_prices p WHERE p.provider = o.provider AND p.model = o.model
)
ORDER BY provider, model, above_tokens
"""

# Only if we have no price of our own.
ADD = """
INSERT INTO own_prices (
    workspace_id, provider, model, input_nanos_per_million, output_nanos_per_million
)
SELECT $1, $2, $3, $4, $5
WHERE NOT EXISTS (SELECT 1 FROM current_prices WHERE provider = $2 AND model = $3)
RETURNING id
"""

REMOVE = """
INSERT INTO own_prices (workspace_id, provider, model)
SELECT workspace_id, provider, model FROM current_own_prices WHERE id = $1 AND workspace_id = $2
RETURNING true
"""


def is_no_key(model: str) -> str:
    if A_KEY.match(model):
        raise ValueError("this looks like a key")
    return model


# The gateway accepts 200 characters for provider/model.
ModelName = Annotated[
    str, Field(max_length=180, pattern=r"^[\x21-\x7e]+$"), AfterValidator(is_no_key)
]
Rate = Annotated[int, Field(ge=1, le=MOST)]


class OwnPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    provider: Annotated[str, AfterValidator(is_known)]
    model: ModelName
    input_nanos_per_million: Rate
    output_nanos_per_million: Rate


class Step(BaseModel):
    above_tokens: int  # these prices count for a request with more input tokens than this
    input_nanos_per_million: int
    output_nanos_per_million: int
    cached_nanos_per_million: int | None
    written_nanos_per_million: int | None


class Model(BaseModel):
    provider: str
    model: str
    prices: list[Step]  # empty: the provider publishes none
    source: str | None  # None: the user's own price, or none
    own_price: UUID | None


@router.get("/models")
async def show(request: Request) -> list[Model]:
    """Of all providers, so that somebody can also choose before adding a key."""
    async with database(request) as connection:
        rows = await connection.fetch(MODELS, request.state.login.workspace)
    found: list[Model] = []
    for row in rows:
        if row["above_tokens"] == 0:
            found.append(Model(**row, prices=[]))
        found[-1].prices.append(Step(**row))
    priced = {(each.provider, each.model) for each in found}
    for id, provider in PROVIDERS.items():
        for model in provider.without_price:
            if (id, model) not in priced:
                found.append(
                    Model(provider=id, model=model, prices=[], source=None, own_price=None)
                )
    return sorted(found, key=lambda each: (each.provider, each.model))


@router.post("/own-prices", status_code=201)
async def add(request: Request) -> dict[str, UUID]:
    """The same for a new price and for another one."""
    login: Login = request.state.login
    asked = await read(request, OwnPrice, HELP)
    if not PROVIDERS[asked.provider].only_tokens(asked.model):
        message = (
            "This model costs more than its tokens, so no price can make a cap hold. "
            "Use it with a key that is marked free."
        )
        raise HTTPException(422, message)
    async with database(request) as connection:
        price = await connection.fetchval(ADD, login.workspace, *asked.model_dump().values())
        if price:
            await record(connection, login, "own_price_set", price)
    if not price:
        raise HTTPException(409, "The gateway already has a price for this model.")
    return {"id": price}


@router.post("/own-prices/{price_id}/remove", status_code=204)
async def remove(request: Request, price_id: UUID) -> None:
    login: Login = request.state.login
    async with database(request) as connection:
        found = await connection.fetchval(REMOVE, price_id, login.workspace)
        if found:
            await record(connection, login, "own_price_removed", price_id)
    if not found:
        raise HTTPException(404, "There is no such price.")
