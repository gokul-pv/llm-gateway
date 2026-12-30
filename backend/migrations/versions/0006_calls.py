"""One record for each call. The table of reservations grows into it."""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    # One row holds the reservation, the cost and the record, so they cannot disagree.
    # A refused call and a call with a free key have no budget.
    op.execute("ALTER TABLE reservations RENAME TO calls")
    op.execute("""
        ALTER TABLE calls
            DROP CONSTRAINT reservations_provider_key_id_fkey,
            ADD FOREIGN KEY (provider_key_id) REFERENCES provider_keys ON DELETE CASCADE,
            ALTER provider_key_id DROP NOT NULL,
            ADD gateway_key_id uuid REFERENCES gateway_keys,
            ADD provider text,
            ADD model text,
            ADD status smallint,
            ADD delay_ms integer,
            ADD input_tokens integer,
            ADD output_tokens integer,
            ADD cached_tokens integer,
            ADD thinking_tokens integer
    """)
    op.execute("CREATE INDEX ON calls (gateway_key_id)")


def downgrade() -> None:
    # Only calls without a cost can be without a budget.
    op.execute("""
        DELETE FROM calls WHERE provider_key_id IS NULL
            OR provider_key_id NOT IN (SELECT provider_key_id FROM budgets)
    """)
    op.execute("""
        ALTER TABLE calls
            DROP CONSTRAINT calls_provider_key_id_fkey,
            ADD CONSTRAINT reservations_provider_key_id_fkey
                FOREIGN KEY (provider_key_id) REFERENCES budgets ON DELETE CASCADE,
            ALTER provider_key_id SET NOT NULL,
            DROP gateway_key_id,
            DROP provider,
            DROP model,
            DROP status,
            DROP delay_ms,
            DROP input_tokens,
            DROP output_tokens,
            DROP cached_tokens,
            DROP thinking_tokens
    """)
    op.execute("ALTER TABLE calls RENAME TO reservations")
