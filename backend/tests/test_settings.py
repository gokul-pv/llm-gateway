import base64
import traceback

import pytest
from pydantic import ValidationError

from backend.shared.settings import GatewaySettings, Settings, load_settings

GOOD = {"LLM_GATEWAY_DATABASE_URL": "postgresql://user:planted-password@localhost/db"}


def test_good_settings_load_and_other_programs_variables_are_ignored():
    settings = load_settings(GOOD | {"PATH": "/bin"}, Settings)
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
        load_settings(environment, Settings)
    assert "planted-password" not in "".join(traceback.format_exception(problem.value))


def test_printing_settings_hides_the_password():
    assert "planted-password" not in repr(load_settings(GOOD, Settings))


DECRYPT = {"LLM_GATEWAY_DECRYPTION_KEY": base64.b64encode(bytes(range(32))).decode()}


def test_only_the_gateway_accepts_the_half_that_decrypts():
    assert load_settings(GOOD | DECRYPT, GatewaySettings).decryption_key
    with pytest.raises(ValidationError):
        load_settings(GOOD | DECRYPT, Settings)
    with pytest.raises(ValidationError):
        load_settings(GOOD, GatewaySettings)


@pytest.mark.parametrize("value", ["", "planted-password", "cGxhbnRlZA==", "é"])
def test_a_wrong_decryption_key_is_refused_without_showing_it(value):
    with pytest.raises(ValidationError) as problem:
        load_settings(GOOD | {"LLM_GATEWAY_DECRYPTION_KEY": value}, GatewaySettings)
    shown = "".join(traceback.format_exception(problem.value))
    assert not value or value not in shown
