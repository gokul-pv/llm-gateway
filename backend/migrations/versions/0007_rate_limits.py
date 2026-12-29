"""What a provider said about its own limits, with each call."""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    # Limits differ between models and change with every call, so they belong to the call. The
    # settlement writes them, which needs no extra statement and no row that all calls wait for.
    op.execute("""
        ALTER TABLE calls
            ADD requests_left bigint, ADD requests_limit bigint,
            ADD tokens_left bigint, ADD tokens_limit bigint
    """)
    # Finds the last call of a key. The old index covers less.
    op.execute("CREATE INDEX calls_last_of_key ON calls (provider_key_id, created_at)")
    op.execute("DROP INDEX reservations_provider_key_id_idx")


def downgrade() -> None:
    op.execute("CREATE INDEX reservations_provider_key_id_idx ON calls (provider_key_id)")
    op.execute("DROP INDEX calls_last_of_key")
    op.execute("""
        ALTER TABLE calls DROP requests_left, DROP requests_limit, DROP tokens_left,
            DROP tokens_limit
    """)
