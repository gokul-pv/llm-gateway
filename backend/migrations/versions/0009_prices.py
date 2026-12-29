"""Prices with a start date and a source, for parts of the input and for long requests."""

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade() -> None:
    # A row is never changed: a new price is a new row with a later date. A model with a higher
    # price for long requests has one row for each step, all with the same date. A row without
    # numbers ends the price: from then on we have none.
    op.execute("""
        ALTER TABLE prices
            ADD starts_on date NOT NULL DEFAULT '2026-01-01',
            ADD above_tokens bigint NOT NULL DEFAULT 0 CHECK (above_tokens >= 0),
            ADD cached_nanos_per_million bigint CHECK (cached_nanos_per_million >= 0),
            ADD written_nanos_per_million bigint CHECK (written_nanos_per_million >= 0),
            ADD source text NOT NULL DEFAULT '',
            ALTER input_nanos_per_million DROP NOT NULL,
            ALTER output_nanos_per_million DROP NOT NULL,
            ADD CONSTRAINT both_or_ended
                CHECK ((input_nanos_per_million IS NULL) = (output_nanos_per_million IS NULL)),
            DROP CONSTRAINT prices_pkey,
            ADD PRIMARY KEY (provider, model, starts_on, above_tokens)
    """)
    op.execute("""
        ALTER TABLE prices ALTER starts_on DROP DEFAULT, ALTER above_tokens DROP DEFAULT,
            ALTER source DROP DEFAULT
    """)
    op.execute("""
        CREATE VIEW current_prices AS
        SELECT * FROM prices p WHERE starts_on = (
            SELECT max(starts_on) FROM prices
            WHERE provider = p.provider AND model = p.model
                AND starts_on <= (now() AT TIME ZONE 'UTC')::date
        ) AND input_nanos_per_million IS NOT NULL
    """)


def downgrade() -> None:
    # The old table has one price for each model. Without the others, a price for short requests
    # would also count for long ones, so such a model loses its price.
    op.execute("CREATE TEMP TABLE kept ON COMMIT DROP AS SELECT * FROM current_prices")
    op.execute(
        "DELETE FROM kept k WHERE EXISTS (SELECT 1 FROM kept WHERE above_tokens > 0"
        " AND provider = k.provider AND model = k.model)"
    )
    op.execute("DROP VIEW current_prices")
    op.execute("DELETE FROM prices")
    op.execute("""
        ALTER TABLE prices DROP CONSTRAINT both_or_ended,
            ALTER input_nanos_per_million SET NOT NULL, ALTER output_nanos_per_million SET NOT NULL,
            DROP CONSTRAINT prices_pkey, DROP starts_on, DROP above_tokens,
            DROP cached_nanos_per_million, DROP written_nanos_per_million, DROP source,
            ADD PRIMARY KEY (provider, model)
    """)
    op.execute("""
        INSERT INTO prices SELECT provider, model, input_nanos_per_million,
            output_nanos_per_million FROM kept
    """)
