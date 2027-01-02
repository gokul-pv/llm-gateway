"""Makes the database of the load test and its owner, who has no right in the product's.

load.sh runs it in the product's control pod, because that one may speak to Postgres. It reads two
lines: the address of the server's administrator, and the password for the new owner.
"""

import asyncio
import sys

import asyncpg

# Postgres itself puts the values in: these commands take no separate ones.
OWNER = """
SELECT format('%s ROLE load_test_owner LOGIN CREATEROLE PASSWORD %L',
    CASE WHEN count(*) = 1 THEN 'ALTER' ELSE 'CREATE' END, $1::text)
FROM pg_roles WHERE rolname = 'load_test_owner'
"""


async def main(administrator: str, password: str) -> None:
    connection = await asyncpg.connect(administrator)
    try:
        await connection.execute(await connection.fetchval(OWNER, password))
        # So that the administrator may hand the database over, and may read it after a restore.
        await connection.execute("GRANT load_test_owner TO CURRENT_USER")
        if not await connection.fetchval("SELECT 1 FROM pg_database WHERE datname = 'load_test'"):
            await connection.execute("CREATE DATABASE load_test OWNER load_test_owner")
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(main(*sys.stdin.read().split()))
