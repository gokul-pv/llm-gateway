"""Postgres itself keeps customers apart, also if a query forgets its condition."""

from alembic import op

revision = "0012"
down_revision = "0011"

# Not sessions, users and workspaces: those answer the question who the customer is.
TABLES = (
    "provider_keys",
    "gateway_keys",
    "budgets",
    "calls",
    "own_prices",
    "fallbacks",
    "audit_log",
)


def upgrade() -> None:
    # The program names the customer in a setting of its connection. Without it, there are no rows.
    # The gateway names "*": it finds a customer by a secret key, and closes calls of all of them.
    # With SELECT, Postgres reads the setting once for each query and not once for each row.
    # The owner of the tables is not limited, so migrations and backups see everything.
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY one_customer ON {table} USING (
                (SELECT current_setting('llm_gateway.workspace', true))
                    IN (workspace_id::text, '*')
            )
        """)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP POLICY one_customer ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
