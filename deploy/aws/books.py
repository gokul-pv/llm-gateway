"""What is in the database, short enough to compare: for deploy/aws/restore.sh.

It runs in the cluster, in the image of the product: python -c "$(cat books.py)" [HOST]. With HOST
it asks that server and not the one in the setting. A restored copy still knows the old password.

For each table it prints the number of rows and one fingerprint of all their content, and for the
records of spending the sums. It prints no name, no address and no key.
"""

import asyncio
import json
import os
import sys
import time
from urllib.parse import urlsplit, urlunsplit

import asyncpg

from backend.shared.settings import MigrationSettings, load_settings

PATIENCE = 600  # seconds to wait for a new server
# Also the one of the load test, if it is there. "rdsadmin" belongs to AWS.
DATABASES = """
SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'rdsadmin' ORDER BY datname
"""
TABLES = """
SELECT quote_ident(tablename) FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename
"""
# One wrong digit in one row changes the fingerprint. The order of the rows does not.
CONTENT = """
SELECT count(*), coalesce(md5(string_agg(md5(t::text), '' ORDER BY md5(t::text))), '') FROM {} t
"""
SUMS = """
SELECT (SELECT coalesce(sum(charged_nanos), 0)::text FROM calls) AS charged_nanos,
    (SELECT count(*) FROM calls WHERE charged_nanos IS NOT NULL) AS settled_calls,
    (SELECT coalesce(sum(spent_nanos), 0)::text FROM budgets) AS spent_nanos,
    (SELECT count(*) FROM budgets b, LATERAL (
        SELECT coalesce(sum(charged_nanos), 0) AS charged,
            coalesce(sum(amount_nanos) FILTER (WHERE charged_nanos IS NULL), 0) AS still_open
        FROM calls WHERE calls.provider_key_id = b.provider_key_id AND calls.month = b.month
    ) c WHERE (b.spent_nanos, b.reserved_nanos) <> (c.charged, c.still_open)) AS wrong_budgets
"""


def address(url: str, database: str = "", host: str = "") -> str:
    parts = urlsplit(url)
    login, _, server = parts.netloc.rpartition("@")
    place = f"{host}:{parts.port or 5432}" if host else server
    return urlunsplit(
        parts._replace(netloc=f"{login}@{place}", path=f"/{database}" if database else parts.path)
    )


async def connect(url: str) -> asyncpg.Connection:
    end = time.monotonic() + PATIENCE
    while True:
        try:
            return await asyncpg.connect(url, timeout=10)
        except asyncpg.InvalidAuthorizationSpecificationError:
            raise  # a wrong password does not get better
        except (OSError, TimeoutError, asyncpg.PostgresError):
            if time.monotonic() > end:
                raise
            await asyncio.sleep(2)


async def read(url: str) -> dict | None:
    connection = await connect(url)
    try:
        # All from one moment, also while somebody writes.
        async with connection.transaction(isolation="repeatable_read", readonly=True):
            await connection.execute("SET LOCAL TimeZone = 'UTC'")
            tables = [name for (name,) in await connection.fetch(TABLES)]
            if "calls" not in tables:
                return None
            content = {
                name: list(await connection.fetchrow(CONTENT.format(name)))  # quoted by Postgres
                for name in tables
            }
            return {"tables": content, **dict(await connection.fetchrow(SUMS))}
    finally:
        await connection.close()


async def main(host: str) -> None:
    settings = load_settings(os.environ, MigrationSettings)
    url = address(settings.database_url.get_secret_value(), host=host)
    connection = await connect(url)
    now = await connection.fetchval("SELECT extract(epoch FROM now())::bigint")
    names = await connection.fetch(DATABASES)
    await connection.close()
    found = {name: await read(address(url, name)) for (name,) in names}
    books = {name: content for name, content in found.items() if content}
    print(json.dumps({"now": now, "books": books}))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else ""))
