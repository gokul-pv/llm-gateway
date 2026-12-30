"""The backup that a user chose for a model: another provider that gets the call if the first fails.

Without this choice, no text ever goes to a second company. See docs/decisions/0011-failover.md.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, TypeAdapter, model_validator

from backend.control.audit import record
from backend.control.body import read
from backend.control.prices import ModelName
from backend.control.provider_keys import is_known
from backend.control.sessions import Login, database

router = APIRouter()

HELP = (
    'Send "model" and "backup", both as provider/model and from two different providers. If the '
    "first provider fails before it answers, the backup's provider gets the whole text of the call."
)

MODEL_NAME = TypeAdapter(ModelName)
REMOVE = """
INSERT INTO fallbacks (workspace_id, model)
SELECT workspace_id, model FROM current_fallbacks WHERE id = $1 AND workspace_id = $2
RETURNING true
"""


def names_a_provider(model: str) -> str:
    provider, _, name = model.partition("/")
    is_known(provider)
    MODEL_NAME.validate_python(name)
    return model


FullName = Annotated[str, AfterValidator(names_a_provider)]


class NewFallback(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    model: FullName
    backup: FullName

    @model_validator(mode="after")
    def of_another_provider(self) -> "NewFallback":
        if self.model.partition("/")[0] == self.backup.partition("/")[0]:
            raise ValueError("the backup needs another provider")
        return self


class Fallback(BaseModel):
    id: UUID
    model: str
    backup: str


@router.get("/fallbacks")
async def show(request: Request) -> list[Fallback]:
    async with database(request) as connection:
        rows = await connection.fetch(
            "SELECT id, model, backup FROM current_fallbacks WHERE workspace_id = $1 "
            "ORDER BY model",
            request.state.login.workspace,
        )
    return [Fallback(**row) for row in rows]


@router.post("/fallbacks", status_code=201)
async def add(request: Request) -> dict[str, UUID]:
    """One backup for each model. A new one takes the place of the old one."""
    login: Login = request.state.login
    asked = await read(request, NewFallback, HELP)
    async with database(request) as connection:
        made = await connection.fetchval(
            "INSERT INTO fallbacks (workspace_id, model, backup) VALUES ($1, $2, $3) RETURNING id",
            login.workspace,
            asked.model,
            asked.backup,
        )
        await record(connection, login, "fallback_set", made)
    return {"id": made}


@router.post("/fallbacks/{fallback_id}/remove", status_code=204)
async def remove(request: Request, fallback_id: UUID) -> None:
    login: Login = request.state.login
    async with database(request) as connection:
        found = await connection.fetchval(REMOVE, fallback_id, login.workspace)
        if found:
            await record(connection, login, "fallback_removed", fallback_id)
    if not found:
        raise HTTPException(404, "There is no such backup.")
