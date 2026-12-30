"""Provider keys: one for each provider, free or paid with a cap. Nobody can read one here again.

A removed key keeps its row, without the key. So its cap and its costs are still there when the
same provider is added again, and a call that is still running can be settled.
"""

from typing import Annotated
from uuid import UUID

import asyncpg
from fastapi import APIRouter, HTTPException, Request
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    computed_field,
    model_validator,
)

from backend.control.audit import record
from backend.control.body import read
from backend.control.sessions import Login, database

# The gateway's own list, so the two programs cannot disagree.
from backend.gateway.providers import PROVIDERS
from backend.shared.keys import KEY_SHAPE, seal_provider_key

router = APIRouter()
# A million dollars in nano-dollars. JavaScript still counts exactly up to 9 times as much.
MOST = 10**15

PAYMENT = (
    '"free": true, or "free": false with "cap_nanos": a whole number of nano-dollars '
    f"(billionths of a dollar) from 1 to {MOST}. A paid key needs a cap."
)
ADD = f'Send "provider" ({", ".join(PROVIDERS)}), "key", and {PAYMENT}'
REPLACE = 'Send {"key": "..."} with the complete new key and nothing else.'


# One step into the index of calls for each key. Only calls of the last day: older numbers say
# nothing about now, and a provider that never sends them must not make us read every call.
LAST_LIMITS = """
SELECT last.* FROM provider_keys k CROSS JOIN LATERAL (
    SELECT provider_key_id, model, created_at AS at, requests_left, requests_limit,
        tokens_left, tokens_limit
    FROM calls c WHERE c.provider_key_id = k.id AND c.created_at > now() - interval '1 day'
        AND (c.requests_limit IS NOT NULL OR c.tokens_limit IS NOT NULL)
    ORDER BY c.created_at DESC LIMIT 1
) last WHERE k.workspace_id = $1
"""


def looks_like_a_key(key: SecretStr) -> SecretStr:
    if not KEY_SHAPE.fullmatch(key.get_secret_value()):
        raise ValueError("this does not look like a provider key")
    return key


def is_known(provider: str) -> str:
    if provider not in PROVIDERS:
        raise ValueError("we do not know this provider")
    return provider


Key = Annotated[SecretStr, AfterValidator(looks_like_a_key)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Payment(Strict):
    free: bool  # always said, so a forgotten cap cannot turn a paid key into a free one
    cap_nanos: Annotated[int, Field(ge=1, le=MOST)] | None = None

    @model_validator(mode="after")
    def paid_with_a_cap(self) -> "Payment":
        if self.free == (self.cap_nanos is not None):
            raise ValueError("a paid key needs a cap, and a free key has none")
        return self


class NewProviderKey(Payment):
    provider: Annotated[str, AfterValidator(is_known)]
    key: Key


class Replacement(Strict):
    key: Key


class ProviderLimits(BaseModel):
    model: str | None
    at: AwareDatetime
    requests_left: int | None
    requests_limit: int | None
    tokens_left: int | None
    tokens_limit: int | None


class ProviderKey(BaseModel):
    id: UUID
    provider: str
    last_four: str
    removed: bool
    free: bool
    cap_nanos: int | None
    spent_nanos: int
    reserved_nanos: int
    # What the provider said with the last call that had these numbers. None: not known yet.
    provider_limits: ProviderLimits | None

    @computed_field
    def notice(self) -> str | None:
        if self.free and not self.removed:
            return (
                "This key is marked free, so its calls have no spending cap. If the provider does "
                "charge for them, the gateway cannot notice or stop it."
            )
        return None


async def find(connection: asyncpg.Connection, login: Login) -> list[ProviderKey]:
    limits = {
        row["provider_key_id"]: ProviderLimits(**row)
        for row in await connection.fetch(LAST_LIMITS, login.workspace)
    }
    rows = await connection.fetch(
        "SELECT k.id, k.provider, k.last_four, k.encrypted_key IS NULL AS removed, k.free, "
        "CASE WHEN NOT k.free THEN b.cap_nanos END AS cap_nanos, "
        # The sums of an earlier month are over. The next call empties them.
        "CASE WHEN b.month = this_month() THEN b.spent_nanos ELSE 0 END AS spent_nanos, "
        "CASE WHEN b.month = this_month() THEN b.reserved_nanos ELSE 0 END AS reserved_nanos "
        "FROM provider_keys k LEFT JOIN budgets b ON b.provider_key_id = k.id "
        "WHERE k.workspace_id = $1 ORDER BY k.provider",
        login.workspace,
    )
    return [ProviderKey(**row, provider_limits=limits.get(row["id"])) for row in rows]


async def lock(connection: asyncpg.Connection, login: Login, key_id: UUID) -> asyncpg.Record | None:
    """Changes to the same key wait for each other here, so each entry fits what happened.

    NO KEY: a call locks the budget and then, more weakly, this row. With the full lock, a call and
    a change of the cap could wait for each other.
    """
    return await connection.fetchrow(
        "SELECT provider, free, encrypted_key IS NULL AS removed FROM provider_keys "
        "WHERE id = $1 AND workspace_id = $2 FOR NO KEY UPDATE",
        key_id,
        login.workspace,
    )


async def set_cap(connection: asyncpg.Connection, login: Login, key_id: UUID, cap: int) -> None:
    """Only the cap. What was spent and reserved stays."""
    await connection.execute(
        "INSERT INTO budgets (provider_key_id, workspace_id, cap_nanos) VALUES ($1, $2, $3) "
        "ON CONFLICT (provider_key_id) DO UPDATE SET cap_nanos = excluded.cap_nanos",
        key_id,
        login.workspace,
        cap,
    )


def not_found() -> HTTPException:
    return HTTPException(404, "There is no such provider key.")


@router.get("/provider-keys")
async def show(request: Request) -> list[ProviderKey]:
    """Also the removed ones, because their costs stay."""
    async with database(request) as connection:
        return await find(connection, request.state.login)


@router.post("/provider-keys", status_code=201)
async def add(request: Request) -> ProviderKey:
    login: Login = request.state.login
    asked = await read(request, NewProviderKey, ADD)
    key = asked.key.get_secret_value()
    sealed = seal_provider_key(request.app.state.public_key, login.workspace, asked.provider, key)
    async with database(request) as connection:
        # A removed key of this provider comes back to life here, with its old budget.
        key_id = await connection.fetchval(
            "INSERT INTO provider_keys (workspace_id, provider, encrypted_key, last_four, free) "
            "VALUES ($1, $2, $3, $4, $5) ON CONFLICT (workspace_id, provider) DO UPDATE SET "
            "encrypted_key = excluded.encrypted_key, last_four = excluded.last_four, "
            "free = excluded.free WHERE provider_keys.encrypted_key IS NULL RETURNING id",
            login.workspace,
            asked.provider,
            sealed,
            key[-4:],
            asked.free,
        )
        if key_id:
            if asked.cap_nanos is not None:
                await set_cap(connection, login, key_id, asked.cap_nanos)
            await record(connection, login, "provider_key_added", key_id)
            added = next(k for k in await find(connection, login) if k.id == key_id)
    if not key_id:
        raise HTTPException(409, "There is already a key for this provider. Replace it instead.")
    return added


@router.post("/provider-keys/{key_id}/replace", status_code=204)
async def replace(request: Request, key_id: UUID) -> None:
    """The cap and the costs stay. A call that is already running finishes with the old key."""
    login: Login = request.state.login
    asked = await read(request, Replacement, REPLACE)
    key = asked.key.get_secret_value()
    async with database(request) as connection:
        found = await lock(connection, login, key_id)
        if found and not found["removed"]:
            public = request.app.state.public_key
            await connection.execute(
                "UPDATE provider_keys SET encrypted_key = $3, last_four = $4 "
                "WHERE id = $1 AND workspace_id = $2",
                key_id,
                login.workspace,
                seal_provider_key(public, login.workspace, found["provider"], key),
                key[-4:],
            )
            await record(connection, login, "provider_key_replaced", key_id)
    if not found or found["removed"]:
        raise not_found()


@router.post("/provider-keys/{key_id}/cap", status_code=204)
async def change_cap(request: Request, key_id: UUID) -> None:
    """Another cap, or from free to paid and back. A free key's old costs wait in its budget."""
    login: Login = request.state.login
    asked = await read(request, Payment, f"Send {PAYMENT}")
    async with database(request) as connection:
        found = await lock(connection, login, key_id)
        if found and not found["removed"]:
            old = await connection.fetchval(
                "SELECT cap_nanos FROM budgets WHERE provider_key_id = $1 AND workspace_id = $2",
                key_id,
                login.workspace,
            )
            if found["free"] != asked.free or asked.cap_nanos not in (None, old):
                await connection.execute(
                    "UPDATE provider_keys SET free = $3 WHERE id = $1 AND workspace_id = $2",
                    key_id,
                    login.workspace,
                    asked.free,
                )
                if asked.cap_nanos is not None:
                    await set_cap(connection, login, key_id, asked.cap_nanos)
                await record(connection, login, "provider_key_cap_changed", key_id)
    if not found or found["removed"]:
        raise not_found()


@router.post("/provider-keys/{key_id}/remove", status_code=204)
async def remove(request: Request, key_id: UUID) -> None:
    """The gateway refuses the next call. A call that is already running finishes and is charged."""
    login: Login = request.state.login
    async with database(request) as connection:
        found = await lock(connection, login, key_id)
        if found and not found["removed"]:
            await connection.execute(
                "UPDATE provider_keys SET encrypted_key = NULL, last_four = '' "
                "WHERE id = $1 AND workspace_id = $2",
                key_id,
                login.workspace,
            )
            await record(connection, login, "provider_key_removed", key_id)
    if not found:
        raise not_found()
