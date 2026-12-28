import traceback

import pytest
from pydantic import ValidationError

from backend.shared.settings import load_settings

GOOD = {"LLM_GATEWAY_DATABASE_URL": "postgresql://user:planted-password@localhost/db"}


def test_good_settings_load_and_other_programs_variables_are_ignored():
    settings = load_settings(GOOD | {"PATH": "/bin"})
    assert settings.database_url.get_secret_value() == GOOD["LLM_GATEWAY_DATABASE_URL"]


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"LLM_GATEWAY_DATABASE_URL": ""},
        {"LLM_GATEWAY_DATABASE_URL": "mysql://user:planted-password@localhost/db"},
        # No database name: the driver would silently pick a default one.
        {"LLM_GATEWAY_DATABASE_URL": "postgresql://user:planted-password@localhost"},
        {"LLM_GATEWAY_DATABASE_URL": "postgresql://"},
        # "/", "#", "?" and "[" in a password must be escaped. The driver's own error for
        # these would print a part of the password.
        {"LLM_GATEWAY_DATABASE_URL": "postgresql://user:planted-password/x@localhost/db"},
        {"LLM_GATEWAY_DATABASE_URL": "postgresql://user:planted-password#x@localhost/db"},
        {"LLM_GATEWAY_DATABASE_URL": "postgresql://user:planted-password?x@localhost/db"},
        {"LLM_GATEWAY_DATABASE_URL": "postgresql://user:planted-password[x@localhost/db"},
        {"LLM_GATEWAY_DATABASE_URL": "postgresql://user:12/planted-password@localhost/db"},
        GOOD | {"LLM_GATEWAY_DATABSE_URL": "planted-password"},  # a spelling mistake
    ],
)
def test_a_wrong_setting_is_refused_without_showing_its_value(environment):
    with pytest.raises(ValidationError) as problem:
        load_settings(environment)
    assert "planted-password" not in "".join(traceback.format_exception(problem.value))


def test_printing_settings_hides_the_password():
    assert "planted-password" not in repr(load_settings(GOOD))
