"""What the running programs may do in the database.

They use a database user of their own, which does not own the tables. A database change does not
make that user, because users belong to the whole server. make_user is a step of its own. See
docs/decisions/0014-gateway-keys-and-audit-log.md.
"""

from urllib.parse import unquote, urlsplit

import asyncpg
from pydantic import SecretStr

from backend.shared.service import TOO_POWERFUL

# Only what the programs do today. A new table, or a new kind of access, needs a line here.
# Nobody gets DELETE on workspaces or users: Postgres deletes what belongs to them with the
# rights of the owner, so that would be a way to empty the audit log. Postgres itself sets the
# time of an entry. Nobody gets DELETE on provider_keys, budgets or calls either: a new cap
# could then start from zero, and past costs would disappear. Only delete_account can do that, for
# the whole account of a valid session.
RIGHTS = """
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %1$I;
GRANT SELECT, INSERT ON workspaces TO %1$I;
GRANT SELECT, INSERT, UPDATE (login, name, email) ON users TO %1$I;
GRANT SELECT, INSERT, DELETE ON sessions TO %1$I;
GRANT SELECT, INSERT, UPDATE (cancelled_at) ON gateway_keys TO %1$I;
GRANT SELECT, INSERT (workspace_id, user_id, action, subject_id) ON audit_log TO %1$I;
GRANT SELECT, INSERT, UPDATE (encrypted_key, last_four, free) ON provider_keys TO %1$I;
GRANT SELECT ON current_prices, current_own_prices, current_fallbacks, current_own_limits TO %1$I;
GRANT SELECT, INSERT ON own_prices, fallbacks, own_limits TO %1$I;
GRANT SELECT, INSERT, UPDATE (cap_nanos, spent_nanos, reserved_nanos, month) ON budgets TO %1$I;
GRANT SELECT, INSERT, UPDATE (charged_nanos, model, status, delay_ms, total_ms, input_tokens,
    output_tokens, cached_tokens, thinking_tokens, requests_left, requests_limit, tokens_left,
    tokens_limit) ON calls TO %1$I;
GRANT EXECUTE ON FUNCTION delete_account TO %1$I;
"""


async def make_user(url: str, user: str, app_url: SecretStr) -> None:
    """Make the user of the programs if it is missing, with the password from their address. Another
    password there replaces the old one."""
    parts = urlsplit(app_url.get_secret_value())
    if unquote(parts.username or "") != user or not parts.password:
        raise ValueError(f"LLM_GATEWAY_APP_DATABASE_URL must name the user {user} and a password")
    connection = await asyncpg.connect(url)
    try:
        found = await connection.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", user)
        # Like GRANT below, this takes no separate values. Postgres quotes the two itself.
        command = await connection.fetchval(
            "SELECT format($1, $2::text, $3::text)",
            f"{'ALTER' if found else 'CREATE'} ROLE %I LOGIN PASSWORD %L",
            user,
            unquote(parts.password),
        )
        await connection.execute(command)
    finally:
        await connection.close()


async def give_rights(url: str, user: str) -> None:
    """Take away what the user had on our tables, and give exactly the rights above."""
    connection = await asyncpg.connect(url)
    try:
        async with connection.transaction():
            # GRANT takes no separate values, so Postgres itself puts the name in safely.
            grants = await connection.fetchval("SELECT format($1, $2::text)", RIGHTS, user)
            await connection.execute(grants)
            if await connection.fetchval(TOO_POWERFUL, user):
                raise ValueError(
                    "this user can change the audit log or see around the rules for rows anyway; "
                    "make a separate one"
                )
    finally:
        await connection.close()
