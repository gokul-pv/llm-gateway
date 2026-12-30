"""Caps that start again each month, and a quick way to find calls that nobody finished."""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    # One clock for all gateways. In UTC, so a month has the same start for everybody.
    op.execute("""
        CREATE FUNCTION this_month() RETURNS date LANGUAGE sql STABLE
        RETURN date_trunc('month', now() AT TIME ZONE 'UTC')::date
    """)
    # The sums in a budget belong to this month. The first call of a new month empties them.
    op.execute("ALTER TABLE budgets ADD month date NOT NULL DEFAULT this_month()")
    # The month whose cap pays for the call. Empty: no cap was involved.
    op.execute("ALTER TABLE calls ADD month date")
    # Until now a cap was one total. All of it counts in the current month, which is the safe side.
    op.execute("""
        UPDATE calls SET month = this_month()
        WHERE provider_key_id IN (SELECT provider_key_id FROM budgets)
    """)
    op.execute("CREATE INDEX calls_open ON calls (created_at) WHERE charged_nanos IS NULL")


def downgrade() -> None:
    op.execute("DROP INDEX calls_open")
    # The sums become a total again, with the calls of earlier months.
    op.execute("""
        UPDATE budgets b SET spent_nanos = b.spent_nanos + c.spent,
            reserved_nanos = b.reserved_nanos + c.reserved
        FROM (
            SELECT provider_key_id, coalesce(sum(charged_nanos), 0) AS spent,
                coalesce(sum(amount_nanos) FILTER (WHERE charged_nanos IS NULL), 0) AS reserved
            FROM calls JOIN budgets USING (provider_key_id)
            WHERE calls.month < budgets.month GROUP BY provider_key_id
        ) c WHERE c.provider_key_id = b.provider_key_id
    """)
    op.execute("ALTER TABLE calls DROP month")
    op.execute("ALTER TABLE budgets DROP month")
    op.execute("DROP FUNCTION this_month()")
