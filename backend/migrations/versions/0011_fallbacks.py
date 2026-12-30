"""The backup that a user chose for a model."""

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade() -> None:
    # As for own prices: each change is a new row, so an entry in the audit log can still be
    # explained later. A row without a backup means that the user removed it.
    op.execute("""
        CREATE TABLE fallbacks (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
            model text NOT NULL,
            backup text,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute("CREATE INDEX ON fallbacks (workspace_id, model, created_at)")
    op.execute("""
        CREATE VIEW current_fallbacks WITH (security_invoker = true) AS
        SELECT * FROM (
            SELECT DISTINCT ON (workspace_id, model) * FROM fallbacks
            ORDER BY workspace_id, model, created_at DESC
        ) latest WHERE backup IS NOT NULL
    """)
    # Each try is a row of its own, because each has its own provider, key and cost. The second one
    # names the first. No foreign key: it would make deleting a customer's calls slow.
    op.execute("ALTER TABLE calls ADD backup_of uuid")


def downgrade() -> None:
    op.execute("ALTER TABLE calls DROP backup_of")
    op.execute("DROP VIEW current_fallbacks")
    op.execute("DROP TABLE fallbacks")
