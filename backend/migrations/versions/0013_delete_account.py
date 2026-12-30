"""Customers can delete their account, and the programs still cannot delete anything else."""

from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade() -> None:
    # Whoever breaks into the control API could delete accounts, and with them the audit log. This
    # trace stays. The id was random and is nowhere else any more, so it does not name a person.
    op.execute("""
        CREATE TABLE deleted_accounts (
            workspace_id uuid PRIMARY KEY,
            deleted_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    # SECURITY DEFINER: it runs with the rights of the owner of the tables. The programs may call it
    # and still not delete a workspace. It needs a valid session, and an empty search_path so that
    # nobody can put another table in the place of ours.
    op.execute("""
        CREATE FUNCTION delete_account(session bytea) RETURNS boolean
        LANGUAGE sql SECURITY DEFINER SET search_path = ''
        BEGIN ATOMIC
            INSERT INTO public.deleted_accounts (workspace_id)
            SELECT workspace_id FROM public.sessions
            WHERE token_hash = session AND expires_at > now();
            DELETE FROM public.workspaces WHERE id = (
                SELECT workspace_id FROM public.sessions
                WHERE token_hash = session AND expires_at > now()
            ) RETURNING true;
        END
    """)
    op.execute("REVOKE ALL ON FUNCTION delete_account FROM PUBLIC")
    # The list of a customer's entries and the number of a day's changes both go by time.
    op.execute("DROP INDEX audit_log_workspace_id_idx")
    op.execute("CREATE INDEX ON audit_log (workspace_id, created_at)")


def downgrade() -> None:
    op.execute("DROP INDEX audit_log_workspace_id_created_at_idx")
    op.execute("CREATE INDEX ON audit_log (workspace_id)")
    op.execute("DROP FUNCTION delete_account")
    op.execute("DROP TABLE deleted_accounts")
