"""Postgres itself protects the audit log from the running programs."""

import asyncio
import subprocess
import sys
from collections.abc import Iterator
from uuid import uuid4

import asyncpg
import pytest

from backend.migrations.rights import give_rights
from backend.tests.customer import query
from backend.tests.database import as_user, dump, naming, new_user, prepare
from backend.tests.test_apps import APPS
from experiments.common.processes import ROOT, clean_env, on_postgres, running_app

ENTRY = """
WITH w AS (INSERT INTO workspaces DEFAULT VALUES RETURNING id),
     u AS (INSERT INTO users (workspace_id, github_id) SELECT id, 1 FROM w RETURNING *)
INSERT INTO audit_log (workspace_id, user_id, action, subject_id)
SELECT workspace_id, id, 'gateway_key_created', gen_random_uuid() FROM u
"""


@pytest.mark.parametrize(
    "attack",
    [
        "UPDATE audit_log SET action = 'nothing'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
        "DROP TABLE audit_log",
        "ALTER TABLE audit_log DISABLE TRIGGER ALL",
        "INSERT INTO audit_log SELECT * FROM audit_log ON CONFLICT (id) DO UPDATE SET action = ''",
        # Postgres would delete the entries too, with the rights of the owner.
        "DELETE FROM workspaces",
        "TRUNCATE workspaces CASCADE",
        "DELETE FROM users",
        # An account that belongs to somebody else from now on.
        "UPDATE users SET github_id = 2",
        # An entry with a false time.
        "INSERT INTO audit_log (workspace_id, user_id, action, subject_id, created_at) "
        "SELECT workspace_id, id, 'gateway_key_created', id, '2020-01-01' FROM users",
        # What a cancelled key was called, and whose it was, is history as well.
        "DELETE FROM gateway_keys",
        "UPDATE gateway_keys SET name = 'other'",
        # A new cap from zero, or a key and its costs moved to somebody else.
        "DELETE FROM provider_keys",
        "DELETE FROM budgets",
        "DELETE FROM calls",
        "UPDATE calls SET amount_nanos = 0",
        "UPDATE calls SET gateway_key_id = NULL",
        "UPDATE provider_keys SET workspace_id = gen_random_uuid()",
        "UPDATE provider_keys SET provider = 'other'",
        "UPDATE budgets SET provider_key_id = gen_random_uuid()",
    ],
)
def test_the_programs_cannot_change_history(database_url, app_user, attack):
    # For all customers, so that only the missing right can stop an attack.
    ours = naming(prepare(database_url, app_user), "*")
    query(ours, ENTRY)  # adding is allowed
    before = dump(database_url)
    assert "gateway_key_created" in before
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        query(ours, attack)
    assert dump(database_url) == before


def test_an_account_can_still_be_deleted_by_the_owner_of_the_tables(database_url, app_user):
    """For task 1.11: the log does not stand in the way."""
    query(naming(prepare(database_url, app_user), "*"), ENTRY)
    query(database_url, "DELETE FROM workspaces")
    assert "gateway_key_created" not in dump(database_url)


def test_giving_rights_again_takes_away_what_is_not_on_the_list(database_url, app_user):
    ours = prepare(database_url, app_user)
    query(database_url, f"GRANT ALL ON audit_log TO {app_user}")
    prepare(database_url, app_user)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        query(ours, "DELETE FROM audit_log")


@pytest.fixture
def two_users(postgres_server) -> Iterator[tuple[str, str]]:
    """Name it before database_url: then the database goes first, also after a failure. Postgres
    keeps a user who still has a right in some database."""
    with new_user(postgres_server) as owner, new_user(postgres_server) as member:
        on_postgres(postgres_server, f"GRANT {owner} TO {member}")
        yield owner, member


@pytest.mark.parametrize("thing", ["TABLE audit_log", "SCHEMA public"])
def test_a_user_who_can_act_as_the_owner_gets_no_rights(two_users, database_url, app_user, thing):
    owner, member = two_users
    prepare(database_url, app_user)
    query(database_url, f"ALTER {thing} OWNER TO {owner}")
    for user in two_users:
        with pytest.raises(ValueError, match="make a separate one"):
            asyncio.run(give_rights(database_url, user))
    # Nothing of the failed attempt stays.
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        query(as_user(database_url, member), "SELECT * FROM budgets")


def test_a_right_that_everyone_has_is_noticed(database_url, app_user):
    prepare(database_url, app_user)
    query(database_url, "GRANT DELETE ON workspaces TO PUBLIC")
    with pytest.raises(ValueError, match="can change the audit log"):
        asyncio.run(give_rights(database_url, app_user))


def test_a_strange_user_name_is_only_a_name(database_url, app_user):
    prepare(database_url, app_user)
    with pytest.raises(asyncpg.UndefinedObjectError):
        asyncio.run(give_rights(database_url, f"{app_user}; DROP TABLE audit_log; --"))
    assert query(database_url, "SELECT to_regclass('audit_log') IS NOT NULL AS there")["there"]


def test_the_command_gives_the_rights(database_url, app_user):
    prepare(database_url, app_user)
    query(database_url, f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {app_user}")
    program = [sys.executable, "-m", "backend.migrations.run", "rights", app_user]
    subprocess.run(  # noqa: S603  our own program
        program, cwd=ROOT, env=clean_env(LLM_GATEWAY_DATABASE_URL=database_url), check=True
    )
    query(naming(as_user(database_url, app_user), "*"), ENTRY)


def test_the_command_makes_the_user_once_and_changes_the_password(database_url, app_user):
    fresh = f"{app_user}_2"
    shown = "SELECT rolcanlogin, rolsuper, rolpassword FROM pg_authid WHERE rolname = $1"

    def run(user: str, password: str) -> subprocess.CompletedProcess:
        ours = f"postgresql://{user}:{password}@db.example.com/gateway"
        addresses = {
            "LLM_GATEWAY_DATABASE_URL": database_url,
            "LLM_GATEWAY_APP_DATABASE_URL": ours,
        }
        command = [sys.executable, "-m", "backend.migrations.run", "user", fresh]
        return subprocess.run(  # noqa: S603  our own program
            command, cwd=ROOT, env=clean_env(**addresses), capture_output=True, text=True
        )

    try:
        assert run(fresh, "planted%2Fone'").returncode == 0
        first = query(database_url, shown, fresh)
        assert first["rolcanlogin"] and not first["rolsuper"] and first["rolpassword"]
        assert run(fresh, "planted-two").returncode == 0
        assert query(database_url, shown, fresh)["rolpassword"] != first["rolpassword"]
        # An address for somebody else is a mistake, and the message must not show the password.
        wrong = run(app_user, "planted-three")
        assert wrong.returncode and f"must name the user {fresh}" in wrong.stderr
        assert "planted-three" not in wrong.stderr + wrong.stdout
    finally:
        on_postgres(database_url, f"DROP ROLE IF EXISTS {fresh}")


@pytest.mark.parametrize(
    "right",
    [
        None,
        "UPDATE ON audit_log",
        "UPDATE (action) ON audit_log",
        "DELETE ON audit_log",
        "TRUNCATE ON audit_log",
        "DELETE ON workspaces",
        "owner",
    ],
)
@pytest.mark.parametrize(("app", "extra"), APPS)
def test_no_program_starts_if_it_could_change_the_log(database_url, app_user, right, app, extra):
    ours = prepare(database_url, app_user)
    if right == "owner":
        ours = database_url
    elif right:
        query(database_url, f"GRANT {right} TO {app_user}")
    settings = {"LLM_GATEWAY_DATABASE_URL": ours, **extra}
    if right:
        with (
            pytest.raises(RuntimeError, match="stopped early"),
            running_app(app, 1, **settings),
        ):
            pass
    else:
        with running_app(app, 1, **settings):
            pass


def test_an_entry_needs_a_real_user(database_url, app_user):
    ours = naming(prepare(database_url, app_user), "*")
    sql = (
        "WITH w AS (INSERT INTO workspaces DEFAULT VALUES RETURNING id) "
        "INSERT INTO audit_log (workspace_id, user_id, action, subject_id) "
        "SELECT id, $1, 'gateway_key_created', $1 FROM w"
    )
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        query(ours, sql, uuid4())
