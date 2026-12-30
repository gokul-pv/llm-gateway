"""The limits that a user copied from a provider that does not send them."""

from alembic import op

revision = "0017"
down_revision = "0016"


def upgrade() -> None:
    # As for own prices: each change is a new row. One without numbers means that the user removed
    # the limits. An empty number alone means that there is no such limit.
    op.execute("""
        CREATE TABLE own_limits (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
            model text NOT NULL,
            calls_a_minute bigint CHECK (calls_a_minute > 0),
            tokens_a_minute bigint CHECK (tokens_a_minute > 0),
            calls_a_day bigint CHECK (calls_a_day > 0),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute("CREATE INDEX ON own_limits (workspace_id, model, created_at)")
    op.execute("""
        CREATE VIEW current_own_limits WITH (security_invoker = true) AS
        SELECT * FROM (
            SELECT DISTINCT ON (workspace_id, model) * FROM own_limits
            ORDER BY workspace_id, model, created_at DESC
        ) latest WHERE num_nonnulls(calls_a_minute, tokens_a_minute, calls_a_day) > 0
    """)
    # The same rule as for the other tables, see 0012.
    op.execute("ALTER TABLE own_limits ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY one_customer ON own_limits USING (
            (SELECT current_setting('llm_gateway.workspace', true)) IN (workspace_id::text, '*')
        )
    """)


def downgrade() -> None:
    op.execute("DROP VIEW current_own_limits")
    op.execute("DROP TABLE own_limits")
