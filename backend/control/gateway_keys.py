"""Gateway keys: one for each app. The key itself is in one answer only, never in the database."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, ValidationError
from starlette.requests import ClientDisconnect

from backend.control.audit import record
from backend.control.sessions import Login, database
from backend.shared.keys import hash_gateway_key, new_gateway_key

router = APIRouter()
BODY_LIMIT = 10_000  # bytes; anyone with a GitHub account can send us something


def is_readable(name: str) -> str:
    """Postgres cannot store a zero byte, and hidden signs can make two names look the same."""
    if not name.isprintable():
        raise ValueError("no line breaks or hidden signs")
    return name


class NewKey(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
        AfterValidator(is_readable),
    ]


class GatewayKey(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    cancelled_at: datetime | None


class CreatedKey(GatewayKey):
    key: str


async def read_new_key(request: Request) -> NewKey:
    """Read it ourselves: FastAPI has no size limit, and repeats what was sent in its errors."""
    body = b""
    try:
        async for part in request.stream():
            body += part
            if len(body) > BODY_LIMIT:
                raise HTTPException(413, "This request is too large.")
    except ClientDisconnect:
        raise HTTPException(400, "The request ended too early.") from None
    try:
        return NewKey.model_validate_json(body)
    except ValidationError:
        message = 'Send {"name": "..."} with 1 to 100 visible characters.'
        raise HTTPException(422, message) from None


@router.post("/gateway-keys", status_code=201)
async def create(request: Request) -> CreatedKey:
    login: Login = request.state.login
    asked = await read_new_key(request)
    key = new_gateway_key()
    async with database(request) as connection:
        row = await connection.fetchrow(
            "INSERT INTO gateway_keys (workspace_id, name, key_hash) VALUES ($1, $2, $3) "
            "RETURNING id, name, created_at, cancelled_at",
            login.workspace,
            asked.name,
            hash_gateway_key(key),
        )
        await record(connection, login, "gateway_key_created", row["id"])
    return CreatedKey(**row, key=key)


@router.get("/gateway-keys")
async def show(request: Request) -> list[GatewayKey]:
    """Also the cancelled ones, because their names and past costs stay."""
    async with database(request) as connection:
        rows = await connection.fetch(
            "SELECT id, name, created_at, cancelled_at FROM gateway_keys "
            "WHERE workspace_id = $1 ORDER BY created_at, id",
            request.state.login.workspace,
        )
    return [GatewayKey(**row) for row in rows]


@router.post("/gateway-keys/{key_id}/cancel", status_code=204)
async def cancel(request: Request, key_id: UUID) -> None:
    """Works at once: the gateway asks the database for every call. It cannot be undone."""
    login: Login = request.state.login
    async with database(request) as connection:
        # Two at the same moment wait for each other here, so only the first is written down.
        found = await connection.fetchrow(
            "SELECT cancelled_at FROM gateway_keys WHERE id = $1 AND workspace_id = $2 FOR UPDATE",
            key_id,
            login.workspace,
        )
        if found and not found["cancelled_at"]:
            await connection.execute(
                "UPDATE gateway_keys SET cancelled_at = now() WHERE id = $1 AND workspace_id = $2",
                key_id,
                login.workspace,
            )
            await record(connection, login, "gateway_key_cancelled", key_id)
    if not found:
        raise HTTPException(404, "There is no such gateway key.")
