"""People who sign in, and their sessions."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    # GitHub's number for the account. A name or an email can change or move to someone else.
    op.execute("""
        CREATE TABLE users (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL UNIQUE REFERENCES workspaces ON DELETE CASCADE,
            github_id bigint NOT NULL UNIQUE,
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    # The token itself is only in the browser's cookie.
    op.execute("""
        CREATE TABLE sessions (
            token_hash bytea PRIMARY KEY CHECK (length(token_hash) = 32),
            user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
            workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
            expires_at timestamptz NOT NULL
        )
    """)
    op.execute("CREATE INDEX ON sessions (user_id)")
    op.execute("CREATE INDEX ON sessions (workspace_id)")


def downgrade() -> None:
    op.execute("DROP TABLE sessions, users")
