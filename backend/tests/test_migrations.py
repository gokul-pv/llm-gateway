import asyncio

import asyncpg
import pytest
from alembic import command
from alembic.script import ScriptDirectory

from backend.migrations.run import config
from backend.tests.customer import query

FILL = """
WITH w AS (INSERT INTO workspaces DEFAULT VALUES RETURNING id),
     p AS (INSERT INTO provider_keys (workspace_id, provider, encrypted_key)
           SELECT id, 'openai', '\\x00' FROM w RETURNING id, workspace_id),
     b AS (INSERT INTO budgets (provider_key_id, workspace_id, cap_nanos)
           SELECT id, workspace_id, 100 FROM p RETURNING provider_key_id, workspace_id),
     r AS (INSERT INTO calls (provider_key_id, workspace_id, amount_nanos)
           SELECT provider_key_id, workspace_id, 10 FROM b),
     u AS (INSERT INTO users (workspace_id, github_id) SELECT id, 1 FROM w
           RETURNING id, workspace_id),
     s AS (INSERT INTO sessions (token_hash, user_id, workspace_id, expires_at)
           SELECT sha256('fake-token'), id, workspace_id, now() FROM u),
     g AS (INSERT INTO gateway_keys (workspace_id, name, key_hash, cancelled_at)
           SELECT id, name, sha256(name::bytea), cancelled_at
           FROM w, (VALUES ('in use', NULL), ('cancelled', now())) v (name, cancelled_at)
           RETURNING id, workspace_id),
     o AS (INSERT INTO own_prices (workspace_id, provider, model)
           SELECT id, 'openai', 'm' FROM w),
     f AS (INSERT INTO fallbacks (workspace_id, model) SELECT id, 'openai/m' FROM w),
     l AS (INSERT INTO own_limits (workspace_id, model) SELECT id, 'gemini/m' FROM w),
     c AS (INSERT INTO calls (workspace_id, gateway_key_id, amount_nanos, charged_nanos, status)
           SELECT workspace_id, id, 0, 0, 400 FROM g)
INSERT INTO audit_log (workspace_id, user_id, action, subject_id)
SELECT u.workspace_id, u.id, 'gateway_key_created', g.id FROM u, g
"""


async def shape(url: str) -> set[tuple]:
    """Every column of every table, so we can compare two states of the database."""
    connection = await asyncpg.connect(url)
    try:
        rows = await connection.fetch(
            "SELECT table_name, column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema = 'public'"
        )
        return {tuple(row) for row in rows if row["table_name"] != "alembic_version"}
    finally:
        await connection.close()


async def run(url: str, sql: str) -> None:
    connection = await asyncpg.connect(url)
    try:
        await connection.execute(sql)
    finally:
        await connection.close()


def test_only_one_change_is_the_latest():
    """Two branches that both add "the next" change would break the order."""
    heads = ScriptDirectory.from_config(config("postgresql://unused")).get_heads()
    assert len(heads) == 1, f"more than one latest change: {heads}"


@pytest.mark.parametrize("filled", [False, True])
def test_up_down_up(database_url, filled):
    settings = config(database_url)
    command.upgrade(settings, "head")
    first = asyncio.run(shape(database_url))
    assert first
    if filled:
        asyncio.run(run(database_url, FILL))

    command.downgrade(settings, "base")
    assert asyncio.run(shape(database_url)) == set()

    command.upgrade(settings, "head")
    assert asyncio.run(shape(database_url)) == first


def test_deleting_a_workspace_deletes_everything_in_it(database_url):
    command.upgrade(config(database_url), "head")
    asyncio.run(run(database_url, FILL))
    asyncio.run(run(database_url, "DELETE FROM workspaces"))

    async def left() -> int:
        connection = await asyncpg.connect(database_url)
        try:
            return await connection.fetchval(
                "SELECT (SELECT count(*) FROM provider_keys) + (SELECT count(*) FROM gateway_keys)"
                " + (SELECT count(*) FROM budgets) + (SELECT count(*) FROM calls)"
                " + (SELECT count(*) FROM users) + (SELECT count(*) FROM sessions)"
                " + (SELECT count(*) FROM audit_log) + (SELECT count(*) FROM own_prices)"
                " + (SELECT count(*) FROM fallbacks) + (SELECT count(*) FROM own_limits)"
            )
        finally:
            await connection.close()

    assert asyncio.run(left()) == 0


def test_a_cancelled_key_does_not_come_back_when_a_change_is_undone(database_url):
    settings = config(database_url)
    command.upgrade(settings, "head")
    asyncio.run(run(database_url, FILL))
    command.downgrade(settings, "0003")
    assert query(database_url, "SELECT array_agg(name) AS n FROM gateway_keys") == {"n": ["in use"]}


def test_undoing_a_change_keeps_the_costs_of_a_removed_key_and_not_the_key(database_url):
    settings = config(database_url)
    command.upgrade(settings, "head")
    asyncio.run(run(database_url, FILL))
    asyncio.run(run(database_url, "UPDATE provider_keys SET encrypted_key = NULL"))
    asyncio.run(run(database_url, "UPDATE budgets SET spent_nanos = 7"))
    command.downgrade(settings, "0004")
    sql = (
        "SELECT encrypted_key, spent_nanos "
        "FROM provider_keys k JOIN budgets b ON b.provider_key_id = k.id"
    )
    assert query(database_url, sql) == {"encrypted_key": b"", "spent_nanos": 7}


def test_undoing_the_months_makes_one_total_again(database_url):
    settings = config(database_url)
    command.upgrade(settings, "head")
    asyncio.run(run(database_url, FILL))
    for month, charged in (("2020-01-01", "5"), ("2020-02-01", "NULL")):
        asyncio.run(
            run(
                database_url,
                "INSERT INTO calls (provider_key_id, workspace_id, amount_nanos, charged_nanos, "  # noqa: S608
                f"month) SELECT id, workspace_id, 9, {charged}, '{month}' FROM provider_keys",
            )
        )
    asyncio.run(run(database_url, "UPDATE budgets SET spent_nanos = 7, reserved_nanos = 1"))
    command.downgrade(settings, "0007")
    sql = "SELECT spent_nanos, reserved_nanos FROM budgets"
    assert query(database_url, sql) == {"spent_nanos": 12, "reserved_nanos": 10}


def test_undoing_a_change_keeps_every_call_that_has_a_cost(database_url):
    settings = config(database_url)
    command.upgrade(settings, "head")
    asyncio.run(run(database_url, FILL))
    command.downgrade(settings, "0005")
    left = query(database_url, "SELECT count(*) AS n, sum(amount_nanos) AS nanos FROM reservations")
    assert left == {"n": 1, "nanos": 10}
    command.upgrade(settings, "head")
    assert query(database_url, "SELECT sum(amount_nanos) AS nanos FROM calls") == {"nanos": 10}


def test_undoing_the_dates_of_prices_never_makes_a_model_too_cheap(database_url):
    settings = config(database_url)
    command.upgrade(settings, "head")
    for model, start, above, nanos in (
        ("new", "2026-01-01", 0, 1),
        ("new", "2026-01-02", 0, 2),
        ("new", "2999-01-01", 0, 3),
        ("long", "2026-01-01", 0, 4),
        ("long", "2026-01-01", 9, 5),
    ):
        sql = (
            "INSERT INTO prices (provider, model, starts_on, above_tokens, source, "
            "input_nanos_per_million, output_nanos_per_million) "
            "VALUES ('openai', $1, $2::text::date, $3, '', $4, 0)"
        )
        query(database_url, sql, model, start, above, nanos)
    ended = "INSERT INTO prices (provider, model, starts_on, above_tokens, source) VALUES "
    query(database_url, ended + "('openai', 'ended', '2026-01-02', 0, '')")
    command.downgrade(settings, "0008")
    # A model that costs more for long requests has no price any more, so it is refused.
    sql = "SELECT array_agg(model || input_nanos_per_million) AS all FROM prices"
    assert query(database_url, sql) == {"all": ["new2"]}
