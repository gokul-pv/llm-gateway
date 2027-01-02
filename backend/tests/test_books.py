"""What deploy/aws/restore.sh compares: the same data gives the same books, any change another."""

import asyncio
import secrets

import asyncpg
import pytest

from backend.tests.customer import add_customer
from backend.tests.database import as_user, new_user, on_postgres, prepare
from deploy.aws.books import address, read
from experiments.cluster.aws.database import main
from experiments.common.processes import new_database

CALL = """
INSERT INTO calls (provider_key_id, workspace_id, amount_nanos, charged_nanos, status, month)
SELECT id, workspace_id, 70, 70, 200, this_month() FROM provider_keys
"""
PAY = "UPDATE budgets SET spent_nanos = spent_nanos + 70"


async def run(url: str, command: str) -> None:
    connection = await asyncpg.connect(url)
    await connection.execute(command)
    await connection.close()


@pytest.mark.parametrize(
    ("change", "wrong_budgets"),
    [
        ("UPDATE calls SET charged_nanos = 71", 1),
        ("UPDATE budgets SET spent_nanos = 69", 1),
        ("UPDATE calls SET created_at = created_at + interval '1 microsecond'", 0),
        (CALL + "; " + PAY, 0),
    ],
)
def test_a_copy_is_the_same_until_something_changes(postgres_server, change, wrong_budgets):
    with new_user(postgres_server) as user, new_database(postgres_server) as url:
        prepare(url, user)
        add_customer(url, cap=1000)
        asyncio.run(run(url, CALL + "; " + PAY))
        books = asyncio.run(read(url))
        assert books and (books["settled_calls"], books["wrong_budgets"]) == (1, 0)
        assert books["charged_nanos"] == books["spent_nanos"] == "70"

        copy = f"llm_gateway_test_{secrets.token_hex(6)}"
        on_postgres(postgres_server, f"CREATE DATABASE {copy} TEMPLATE {url_name(url)}")
        try:
            restored = address(url, copy)
            assert asyncio.run(read(restored)) == books
            asyncio.run(run(restored, change))
            changed = asyncio.run(read(restored))
            assert changed and changed != books
            assert changed["wrong_budgets"] == wrong_budgets
        finally:
            on_postgres(postgres_server, f"DROP DATABASE {copy}")


def url_name(url: str) -> str:
    return url.rpartition("/")[2].partition("?")[0]


def test_only_the_server_or_the_database_changes_in_an_address():
    url = "postgresql://owner:p%2F%40@old.example.com:5432/llm_gateway?sslmode=require"
    assert address(url, host="new.example.com") == url.replace("old", "new")
    assert address(url, "load_test") == url.replace("llm_gateway", "load_test")
    assert address(url) == url


def test_the_load_test_has_an_owner_without_rights_in_the_product(postgres_server):
    """With an administrator who is no superuser, as at Amazon."""

    async def value(url: str, query: str) -> object:
        connection = await asyncpg.connect(url)
        try:
            return await connection.fetchval(query)
        finally:
            await connection.close()

    if asyncio.run(
        value(postgres_server, "SELECT 1 FROM pg_roles WHERE rolname LIKE 'load_test%'")
    ):
        pytest.skip("this server has a load test already, and it is not ours")
    with new_user(postgres_server) as admin, new_user(postgres_server) as app:
        on_postgres(postgres_server, f"ALTER ROLE {admin} CREATEDB CREATEROLE")
        server = as_user(postgres_server, admin)
        product = f"llm_gateway_test_{secrets.token_hex(6)}"
        on_postgres(postgres_server, f"CREATE DATABASE {product} OWNER {admin}")
        try:
            prepare(address(server, product), app)
            for _ in range(2):  # a second try after a failure changes nothing
                asyncio.run(main(server, "fake-password"))
            owner = as_user(address(postgres_server, "load_test"), "load_test_owner")
            prepare(owner, app)
            add_customer(owner, cap=1000)
            asyncio.run(run(owner, CALL + "; " + PAY))
            # After a restore, the administrator sees all rows, in spite of the rules for rows.
            books = asyncio.run(read(address(server, "load_test")))
            assert books and books["settled_calls"] == 1 and books["wrong_budgets"] == 0
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                asyncio.run(value(as_user(address(postgres_server, product), "load_test_owner"),
                                  "SELECT count(*) FROM calls"))  # fmt: skip
        finally:
            on_postgres(postgres_server, "DROP DATABASE IF EXISTS load_test")
            on_postgres(postgres_server, f"DROP DATABASE {product}")
            on_postgres(postgres_server, "DROP ROLE IF EXISTS load_test_owner")
