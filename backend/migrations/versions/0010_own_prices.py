"""A user's own price for a model that is not in our list."""

from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade() -> None:
    # Each change is a new row, so it stays clear which price a cap was checked with. A row without
    # numbers means that the user removed the price.
    op.execute("""
        CREATE TABLE own_prices (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
            provider text NOT NULL,
            model text NOT NULL,
            input_nanos_per_million bigint CHECK (input_nanos_per_million > 0),
            output_nanos_per_million bigint CHECK (output_nanos_per_million > 0),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            CHECK ((input_nanos_per_million IS NULL) = (output_nanos_per_million IS NULL))
        )
    """)
    op.execute("CREATE INDEX ON own_prices (workspace_id, provider, model, created_at)")
    # With the rights of the program that asks, not with those of the owner.
    op.execute("""
        CREATE VIEW current_own_prices WITH (security_invoker = true) AS
        SELECT * FROM (
            SELECT DISTINCT ON (workspace_id, provider, model) * FROM own_prices
            ORDER BY workspace_id, provider, model, created_at DESC
        ) latest WHERE input_nanos_per_million IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("DROP VIEW current_own_prices")
    op.execute("DROP TABLE own_prices")
