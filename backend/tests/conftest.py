"""Every test gets its own new database, and only that one is removed afterwards."""

import os
from collections.abc import Iterator

import pytest

from backend.tests.database import new_user
from experiments.common.processes import (
    PostgresUnavailable,
    new_database,
    throwaway_postgres,
)


@pytest.fixture(scope="session")
def postgres_server() -> Iterator[str]:
    if server := os.environ.get("POSTGRES_SERVER"):
        yield server
    elif os.environ.get("REQUIRE_POSTGRES") == "1":
        try:
            with throwaway_postgres() as server:
                yield server
        except PostgresUnavailable as problem:
            pytest.exit(f"Postgres cannot start here: {problem}", returncode=1)
    else:
        pytest.skip("set REQUIRE_POSTGRES=1 or POSTGRES_SERVER to run the Postgres tests")


@pytest.fixture
def database_url(postgres_server: str) -> Iterator[str]:
    with new_database(postgres_server) as url:
        yield url


@pytest.fixture(scope="session")
def app_user(postgres_server: str) -> Iterator[str]:
    """The user of the running programs. Databases are gone before it is removed."""
    with new_user(postgres_server) as name:
        yield name
