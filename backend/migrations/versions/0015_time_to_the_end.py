"""How long a call took until its last piece. Older calls keep an empty value."""

from alembic import op

revision = "0015"
down_revision = "0014"


def upgrade() -> None:
    op.execute("ALTER TABLE calls ADD total_ms integer")


def downgrade() -> None:
    op.execute("ALTER TABLE calls DROP total_ms")
