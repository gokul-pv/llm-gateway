"""What GitHub says about a person, so that the page can show who is signed in."""

from alembic import op

revision = "0016"
down_revision = "0015"


def upgrade() -> None:
    # Empty until somebody signs in again. GitHub's number still says who it is: all of these can
    # change or move to another person.
    op.execute("ALTER TABLE users ADD login text, ADD name text, ADD email text")
    # So everybody signs in once more, and nobody is signed in without a name.
    op.execute("DELETE FROM sessions")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP login, DROP name, DROP email")
