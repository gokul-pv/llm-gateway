"""A database as the running programs see it: with a user of their own and few rights."""

import asyncio
import contextlib
import secrets
from collections.abc import Iterator
from urllib.parse import urlsplit

import asyncpg
from alembic import command

from backend.migrations.rights import give_rights
from backend.migrations.run import config
from backend.shared.service import WORKSPACE
from experiments.common.processes import on_postgres


@contextlib.contextmanager
def new_user(server: str) -> Iterator[str]:
    """Make a database user with a random name, and remove only that one afterwards.

    Users belong to the whole server. CREATE fails if the name exists, so no other one is touched.
    """
    name = f"llm_gateway_test_{secrets.token_hex(6)}"
    on_postgres(server, f"CREATE ROLE {name} LOGIN")
    try:
        yield name
    finally:
        on_postgres(server, f"DROP ROLE {name}")


def as_user(url: str, user: str) -> str:
    """The same address, for another user. The test servers ask for no password."""
    parts = urlsplit(url)
    host = parts.netloc.rpartition("@")[2]
    return f"{parts.scheme}://{user}@{host}{parts.path}" + (
        f"?{parts.query}" if parts.query else ""
    )


def naming(url: str, workspace: object) -> str:
    """Name a customer, as the programs do. "*" means all of them."""
    return f"{url}{'&' if '?' in url else '?'}{WORKSPACE}={workspace}"


def prepare(url: str, user: str) -> str:
    """Make the tables and give the rights, as an operator does. Returns the programs' address."""
    command.upgrade(config(url), "head")
    asyncio.run(give_rights(url, user))
    return as_user(url, user)


def dump(url: str) -> str:
    """Everything in every table, as text."""

    async def read() -> str:
        connection = await asyncpg.connect(url)
        try:
            tables = await connection.fetch(
                "SELECT quote_ident(tablename) FROM pg_tables WHERE schemaname = 'public'"
            )
            found = ""
            for (table,) in tables:
                rows = await connection.fetch(f"SELECT t::text FROM {table} t")  # noqa: S608
                found += "".join(f"{table}: {row[0]}\n" for row in rows)
            return found
        finally:
            await connection.close()

    return asyncio.run(read())


UNEQUAL = """
SELECT b.*, c.* FROM budgets b LEFT JOIN LATERAL (
    SELECT coalesce(sum(charged_nanos), 0) AS charged,
        coalesce(sum(amount_nanos) FILTER (WHERE charged_nanos IS NULL), 0) AS still_open
    FROM calls WHERE calls.provider_key_id = b.provider_key_id AND calls.month = b.month
) c ON true
WHERE (b.spent_nanos, b.reserved_nanos) <> (c.charged, c.still_open)
"""


def check_books(url: str) -> None:
    """For each key, the records of its month and the budget agree to the last nano-dollar."""

    async def read() -> None:
        connection = await asyncpg.connect(url)
        try:
            assert [dict(row) for row in await connection.fetch(UNEQUAL)] == []
            assert await connection.fetchval("SELECT count(*) FROM calls"), "nothing to compare"
        finally:
            await connection.close()

    asyncio.run(read())
