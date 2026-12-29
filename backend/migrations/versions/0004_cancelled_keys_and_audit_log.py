"""Gateway keys can be cancelled, and every change to a key is written down."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    # A cancelled key keeps its row, because its name and past costs stay visible.
    op.execute("ALTER TABLE gateway_keys ADD cancelled_at timestamptz")
    # Entries leave only together with their workspace. An entry names the thing by its id and
    # has no free text, so it cannot contain a key.
    op.execute("""
        CREATE TABLE audit_log (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
            user_id uuid NOT NULL REFERENCES users,
            action text NOT NULL,
            subject_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ON audit_log (workspace_id)")
    op.execute("CREATE INDEX ON audit_log (user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE audit_log")
    # Without the column a cancelled key would work again, so it has to go.
    op.execute("DELETE FROM gateway_keys WHERE cancelled_at IS NOT NULL")
    op.execute("ALTER TABLE gateway_keys DROP COLUMN cancelled_at")
