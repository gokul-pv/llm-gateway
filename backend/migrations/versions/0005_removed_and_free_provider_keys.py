"""A removed provider key keeps its row, and with it the cap and the past costs."""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    # No encrypted key means that it was removed. The row stays, because deleting it would also
    # delete the budget and the reservations of calls that are still running.
    op.execute("""
        ALTER TABLE provider_keys
            ALTER encrypted_key DROP NOT NULL,
            ADD last_four text NOT NULL DEFAULT '',
            ADD free boolean NOT NULL DEFAULT false
    """)


def downgrade() -> None:
    # An empty value never opens, so a removed key stays unusable and its costs are kept.
    op.execute("UPDATE provider_keys SET encrypted_key = '' WHERE encrypted_key IS NULL")
    op.execute("""
        ALTER TABLE provider_keys
            ALTER encrypted_key SET NOT NULL,
            DROP last_four,
            DROP free
    """)
