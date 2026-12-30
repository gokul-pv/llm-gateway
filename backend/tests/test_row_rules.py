"""Postgres shows a program only the rows of the customer that it named.

test_two_customers.py has the proof for the control API: there, all queries forget their condition.
"""

from uuid import UUID, uuid4

import asyncpg
import pytest

from backend.tests.customer import Customer, add_customer, query
from backend.tests.database import naming, new_user, prepare
from experiments.common.processes import on_postgres

# The first two say who the customer is, so they are read before anybody can name one. The programs
# have no right to read the third.
WITHOUT_RULE = {"sessions", "users", "deleted_accounts"}
FILL = """
WITH u AS (INSERT INTO users (workspace_id, github_id) VALUES ($1, $2) RETURNING *),
     p AS (INSERT INTO own_prices (workspace_id, provider, model) VALUES ($1, 'openai', 'x')),
     f AS (INSERT INTO fallbacks (workspace_id, model) VALUES ($1, 'openai/x')),
     l AS (INSERT INTO own_limits (workspace_id, model) VALUES ($1, 'gemini/x')),
     c AS (INSERT INTO calls (workspace_id, provider_key_id, amount_nanos, month)
           VALUES ($1, $3, 1, this_month()))
INSERT INTO audit_log (workspace_id, user_id, action, subject_id)
SELECT $1, id, 'gateway_key_created', id FROM u
"""


def count(url: str, table: str) -> int:
    return query(url, f"SELECT count(*) AS n FROM {table}")["n"]  # noqa: S608  names from Postgres


def test_each_customer_sees_only_their_own_rows(database_url, app_user):
    ours = prepare(database_url, app_user)
    both = [add_customer(database_url, 5) for _ in range(2)]
    for number, customer in enumerate(both):
        query(database_url, FILL, customer.workspace, number, customer.provider_key)
    names = query(
        database_url,
        "SELECT array_agg(table_name::text) AS names FROM information_schema.columns "
        "JOIN pg_tables ON tablename = table_name AND schemaname = table_schema "
        "WHERE table_schema = 'public' AND column_name = 'workspace_id'",
    )["names"]
    # A new table needs a rule, or a line above.
    assert set(names) >= WITHOUT_RULE | {"provider_keys", "gateway_keys", "budgets", "calls"}
    for table in set(names) - WITHOUT_RULE:
        assert count(database_url, table) == 2, table
        if table == "audit_log":
            query(database_url, f"GRANT SELECT ON audit_log TO {app_user}")
        for nobody in (ours, naming(ours, ""), naming(ours, uuid4())):
            assert count(nobody, table) == 0, table
        for customer in both:
            assert count(naming(ours, customer.workspace), table) == 1, table
        assert count(naming(ours, "*"), table) == 2, table


@pytest.fixture
def ann_and_ben(database_url, app_user) -> tuple[str, Customer, UUID]:
    ours = prepare(database_url, app_user)
    ann, ben = add_customer(database_url, 5), add_customer(database_url, 5)
    return naming(ours, ann.workspace), ben, ben.workspace


def test_a_change_without_a_condition_stays_with_one_customer(database_url, ann_and_ben):
    as_ann, ben, _ = ann_and_ben
    query(as_ann, "UPDATE budgets SET cap_nanos = 7")
    caps = query(
        database_url, "SELECT array_agg(cap_nanos ORDER BY cap_nanos) AS caps FROM budgets"
    )
    assert caps["caps"] == [5, 7]
    mine = "SELECT cap_nanos FROM budgets WHERE provider_key_id = $1"
    assert query(database_url, mine, ben.provider_key)["cap_nanos"] == 5


def test_nobody_can_write_a_row_for_somebody_else(ann_and_ben):
    as_ann, _, ben = ann_and_ben
    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="row-level security"):
        query(
            as_ann,
            "INSERT INTO own_prices (workspace_id, provider, model) VALUES ($1, 'openai', 'x')",
            ben,
        )


def test_a_user_whom_the_rules_do_not_stop_gets_no_rights(database_url, postgres_server):
    with new_user(postgres_server) as strong:
        on_postgres(postgres_server, f"ALTER ROLE {strong} BYPASSRLS")
        with pytest.raises(ValueError, match="around the rules"):
            prepare(database_url, strong)
