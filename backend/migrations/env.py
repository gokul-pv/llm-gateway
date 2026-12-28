"""Alembic runs this file for every command. We write changes in SQL, without its models."""

import asyncio

import asyncpg
from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool


def apply(connection) -> None:
    context.configure(connection=connection)
    # One transaction: a change that fails halfway leaves nothing behind.
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    url = context.config.attributes["database_url"]
    engine = create_async_engine(
        "postgresql+asyncpg://", async_creator=lambda: asyncpg.connect(url), poolclass=NullPool
    )
    async with engine.connect() as connection:
        await connection.run_sync(apply)


asyncio.run(main())
