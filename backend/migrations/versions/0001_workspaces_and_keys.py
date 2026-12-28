"""Workspaces, provider keys and gateway keys."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE workspaces (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE provider_keys (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
            provider text NOT NULL,
            encrypted_key bytea NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ON provider_keys (workspace_id)")
    # The gateway key itself is shown once and never stored.
    op.execute("""
        CREATE TABLE gateway_keys (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
            name text NOT NULL,
            key_hash bytea NOT NULL UNIQUE CHECK (length(key_hash) = 32),
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ON gateway_keys (workspace_id)")


def downgrade() -> None:
    op.execute("DROP TABLE gateway_keys, provider_keys, workspaces")
