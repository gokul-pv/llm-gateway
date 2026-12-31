import base64
import subprocess
import sys
import traceback

import pytest
from pydantic import ValidationError

from backend.shared.keys import private_key_from_text, public_key_from_text
from backend.shared.settings import (
    ControlSettings,
    GatewaySettings,
    Settings,
    load_settings,
)
from experiments.common.processes import ROOT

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


def test_telemetry_is_off_unless_it_is_set():
    settings = load_settings(GOOD, Settings)
    assert (settings.metrics_port, settings.traces_url) == (None, None)
    more = {"METRICS_PORT": "9464", "TRACES_URL": "http://jaeger.monitoring:4318"}
    settings = load_settings(GOOD | {f"LLM_GATEWAY_{k}": v for k, v in more.items()}, Settings)
    assert (settings.metrics_port, settings.traces_url) == (9464, more["TRACES_URL"])


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("METRICS_PORT", ""),
        ("METRICS_PORT", "0"),
        ("METRICS_PORT", "65536"),
        ("TRACES_URL", ""),
        ("TRACES_URL", "jaeger:4318"),
        ("TRACES_URL", "http://jaeger:4318/"),
        ("TRACES_URL", "http://user:planted-password@jaeger:4318"),
        ("TRACES_URL", "http://jaeger:4318/?key=planted-password"),
        ("VERSION", ""),
        ("VERSION", "1 planted-password"),
    ],
)
def test_a_wrong_telemetry_setting_is_refused(name, value):
    with pytest.raises(ValidationError) as problem:
        load_settings(GOOD | {f"LLM_GATEWAY_{name}": value}, Settings)
    assert "planted-password" not in "".join(traceback.format_exception(problem.value))


def test_printing_settings_hides_the_password():
    assert "planted-password" not in repr(load_settings(GOOD, Settings))


HALF = base64.b64encode(bytes(range(32))).decode()
GITHUB = {
    "LLM_GATEWAY_ENCRYPTION_KEY": f"public-{HALF}",
    "LLM_GATEWAY_PUBLIC_URL": "https://gateway.example.com",
    "LLM_GATEWAY_GATEWAY_URL": "https://api.example.com",
    "LLM_GATEWAY_GITHUB_CLIENT_ID": "fake-id",
    "LLM_GATEWAY_GITHUB_CLIENT_SECRET": "planted-secret",
}


@pytest.mark.parametrize(
    "address",
    ["https://gateway.example.com", "https://a.example:8443", "http://127.0.0.1:8001"],
)
def test_the_control_api_accepts_its_public_address(address):
    settings = load_settings(GOOD | GITHUB | {"LLM_GATEWAY_PUBLIC_URL": address}, ControlSettings)
    assert settings.public_url == address
    assert "planted-secret" not in repr(settings)


@pytest.mark.parametrize(
    "wrong",
    [
        {"LLM_GATEWAY_PUBLIC_URL": address}
        for address in [
            "",
            "http://gateway.example.com",
            "https://gateway.example.com/",
            "https://gateway.example.com\n",
            "https://Gateway.example.com",
            "https://gateway.example.com:443",
            "https://user@gateway.example.com",
            "http://localhost.example.com",
        ]
    ]
    + [{"LLM_GATEWAY_GITHUB_CLIENT_ID": ""}, {"LLM_GATEWAY_GITHUB_CLIENT_SECRET": ""}],
)
def test_a_wrong_login_setting_is_refused(wrong):
    with pytest.raises(ValidationError) as problem:
        load_settings(GOOD | GITHUB | wrong, ControlSettings)
    assert "planted" not in "".join(traceback.format_exception(problem.value))


DECRYPT = {"LLM_GATEWAY_DECRYPTION_KEY": HALF}


def test_only_the_gateway_accepts_the_half_that_decrypts():
    assert load_settings(GOOD | DECRYPT, GatewaySettings).decryption_key
    with pytest.raises(ValidationError):
        load_settings(GOOD | DECRYPT, Settings)
    with pytest.raises(ValidationError):
        load_settings(GOOD | GITHUB | DECRYPT, ControlSettings)
    with pytest.raises(ValidationError):
        load_settings(GOOD, GatewaySettings)


@pytest.mark.parametrize("value", ["", "planted-password", "cGxhbnRlZA==", "é"])
def test_a_wrong_decryption_key_is_refused_without_showing_it(value):
    with pytest.raises(ValidationError) as problem:
        load_settings(GOOD | {"LLM_GATEWAY_DECRYPTION_KEY": value}, GatewaySettings)
    shown = "".join(traceback.format_exception(problem.value))
    assert not value or value not in shown


@pytest.mark.parametrize("value", ["", HALF, "public-", "public-cGxhbnRlZA==", f"public-{HALF}é"])
def test_only_the_half_that_locks_is_accepted_for_locking(value):
    """The two halves have the same length. Swapped, the control API could open every key."""
    with pytest.raises(ValidationError) as problem:
        load_settings(GOOD | GITHUB | {"LLM_GATEWAY_ENCRYPTION_KEY": value}, ControlSettings)
    shown = "".join(traceback.format_exception(problem.value))
    assert HALF not in shown and "backend.shared.keys" in shown


def test_the_half_that_locks_does_not_open():
    with pytest.raises(ValidationError):
        load_settings(GOOD | {"LLM_GATEWAY_DECRYPTION_KEY": f"public-{HALF}"}, GatewaySettings)


def test_the_command_makes_two_halves_that_fit():
    program = [sys.executable, "-m", "backend.shared.keys"]
    made = subprocess.run(program, cwd=ROOT, capture_output=True, text=True, check=True)  # noqa: S603
    lines = dict(line.split("=", 1) for line in made.stdout.splitlines())
    private = private_key_from_text(lines["LLM_GATEWAY_DECRYPTION_KEY"])
    public = public_key_from_text(lines["LLM_GATEWAY_ENCRYPTION_KEY"])
    assert private.public_key() == public
