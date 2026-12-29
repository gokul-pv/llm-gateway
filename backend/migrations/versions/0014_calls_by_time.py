"""The dashboard reads the calls of one customer in one period."""

from alembic import op

revision = "0014"
down_revision = "0013"


def upgrade() -> None:
    op.execute("CREATE INDEX calls_of_customer ON calls (workspace_id, created_at)")
    op.execute("DROP INDEX reservations_workspace_id_idx")


def downgrade() -> None:
    op.execute("CREATE INDEX reservations_workspace_id_idx ON calls (workspace_id)")
    op.execute("DROP INDEX calls_of_customer")
