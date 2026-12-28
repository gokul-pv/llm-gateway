"""Spending caps, one reservation for each call, and prices."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    # One key for each provider, so a model's name is enough to know which key pays.
    op.execute("ALTER TABLE provider_keys ADD UNIQUE (workspace_id, provider)")
    op.execute("DROP INDEX provider_keys_workspace_id_idx")  # the new index covers it
    op.execute("""
        CREATE TABLE budgets (
            provider_key_id uuid PRIMARY KEY REFERENCES provider_keys ON DELETE CASCADE,
            workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
            cap_nanos bigint NOT NULL CHECK (cap_nanos >= 0),
            spent_nanos bigint NOT NULL DEFAULT 0 CHECK (spent_nanos >= 0),
            reserved_nanos bigint NOT NULL DEFAULT 0 CHECK (reserved_nanos >= 0)
        )
    """)
    op.execute("CREATE INDEX ON budgets (workspace_id)")
    # A reservation is open until charged_nanos is known.
    op.execute("""
        CREATE TABLE reservations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            provider_key_id uuid NOT NULL REFERENCES budgets ON DELETE CASCADE,
            workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
            amount_nanos bigint NOT NULL CHECK (amount_nanos >= 0),
            charged_nanos bigint CHECK (charged_nanos >= 0),
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ON reservations (provider_key_id)")
    op.execute("CREATE INDEX ON reservations (workspace_id)")
    # For a million tokens, because the price of one can be a fraction of a nano-dollar.
    op.execute("""
        CREATE TABLE prices (
            provider text NOT NULL,
            model text NOT NULL,
            input_nanos_per_million bigint NOT NULL CHECK (input_nanos_per_million >= 0),
            output_nanos_per_million bigint NOT NULL CHECK (output_nanos_per_million >= 0),
            PRIMARY KEY (provider, model)
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE prices, reservations, budgets")
    op.execute("CREATE INDEX ON provider_keys (workspace_id)")
    op.execute("ALTER TABLE provider_keys DROP CONSTRAINT provider_keys_workspace_id_provider_key")
