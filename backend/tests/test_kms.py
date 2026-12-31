"""The decryption key, locked by a pretend KMS. Never a real AWS account."""

import base64
import subprocess
import sys
import time
import traceback

import pytest
from pydantic import ValidationError

from backend.gateway import kms
from backend.shared.keys import private_key_text
from backend.shared.settings import ControlSettings, GatewaySettings, load_settings
from backend.tests.customer import PRIVATE_KEY
from backend.tests.database import prepare
from backend.tests.pretend_kms import CONTEXT, KEY, LOCKED, running_kms
from backend.tests.test_apps import GITHUB
from experiments.common.processes import ROOT, clean_env, get_json, running_app

TEXT = private_key_text(PRIVATE_KEY)
DATABASE = {"LLM_GATEWAY_DATABASE_URL": "postgresql://user@localhost/db"}
SETTINGS = {"LLM_GATEWAY_LOCKED_DECRYPTION_KEY": LOCKED, "LLM_GATEWAY_KMS_KEY": KEY}
IDENTITY = {
    "AWS_CONTAINER_CREDENTIALS_FULL_URI": "http://127.0.0.1:{port}/v1/credentials",
    "AWS_CONTAINER_AUTHORIZATION_TOKEN": "planted-identity-token",
}
SECRETS = (TEXT, "planted-identity-secret", "planted-identity-token")


def identity(address: str) -> dict[str, str]:
    return {name: value.format(port=address.rsplit(":")[-1]) for name, value in IDENTITY.items()}


@pytest.fixture
def pretend(monkeypatch):
    with running_kms(TEXT.encode()) as service:
        for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_PROFILE"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
        for name, value in identity(service.address).items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(kms, "ADDRESS", service.address)
        yield service


def locked() -> GatewaySettings:
    return load_settings(DATABASE | SETTINGS, GatewaySettings)


def refused(match: str) -> None:
    with pytest.raises(RuntimeError, match=match) as problem:
        kms.decryption_key(locked())
    shown = "".join(traceback.format_exception(problem.value))
    assert not any(secret in shown for secret in SECRETS)


def test_kms_opens_the_key_for_the_right_key_and_context(pretend):
    assert private_key_text(kms.decryption_key(locked())) == TEXT
    assert pretend.asked == [{"CiphertextBlob": LOCKED, "KeyId": KEY, "EncryptionContext": CONTEXT}]


def test_kms_refuses_another_key(pretend):
    pretend.key = KEY.replace("1111", "9999")
    refused("AccessDeniedException")


def test_kms_refuses_another_context(pretend):
    pretend.context = {"purpose": "something else"}
    refused("InvalidCiphertextException")


@pytest.mark.parametrize("opened", [b"", b"\xff\xfe", b"planted", base64.b64encode(b"x" * 31)])
def test_what_kms_opens_must_be_a_key(pretend, opened):
    pretend.opened = opened
    refused("no decryption key in it")


def test_half_a_key_is_not_shown(pretend):
    pretend.opened = TEXT.encode()[:-4]
    with pytest.raises(RuntimeError) as problem:
        kms.decryption_key(locked())
    assert TEXT[:12] not in "".join(traceback.format_exception(problem.value))


def test_a_silent_kms_ends_the_start_in_a_short_time(pretend):
    pretend.silent_seconds = 30
    began = time.monotonic()
    refused("ReadTimeoutError")
    assert time.monotonic() - began < 20


def test_no_connection_to_kms(pretend, monkeypatch):
    monkeypatch.setattr(kms, "ADDRESS", "http://127.0.0.1:1")
    refused("EndpointConnectionError")


def test_the_agent_gives_no_identity(pretend):
    pretend.identity = None
    refused("CredentialRetrievalError")
    assert not pretend.asked


def test_a_stored_aws_password_is_never_used(pretend, monkeypatch):
    monkeypatch.delenv("AWS_CONTAINER_CREDENTIALS_FULL_URI")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "fake-id")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "planted-identity-secret")
    refused("NoCredentialsError")
    assert not pretend.asked


PLAIN = {"LLM_GATEWAY_DECRYPTION_KEY": TEXT}


@pytest.mark.parametrize(
    "ways",
    [
        {},
        PLAIN | SETTINGS,
        PLAIN | {"LLM_GATEWAY_KMS_KEY": KEY},
        {"LLM_GATEWAY_KMS_KEY": KEY},
        {"LLM_GATEWAY_LOCKED_DECRYPTION_KEY": LOCKED},
        SETTINGS | {"LLM_GATEWAY_LOCKED_DECRYPTION_KEY": ""},
        SETTINGS | {"LLM_GATEWAY_LOCKED_DECRYPTION_KEY": "not base64"},
        SETTINGS | {"LLM_GATEWAY_LOCKED_DECRYPTION_KEY": TEXT},  # not locked at all
        SETTINGS | {"LLM_GATEWAY_KMS_KEY": "alias/llm-gateway"},
        SETTINGS | {"LLM_GATEWAY_KMS_KEY": KEY + "\n"},
    ],
)
def test_the_key_comes_in_exactly_one_way(ways):
    with pytest.raises(ValidationError) as problem:
        load_settings(DATABASE | ways, GatewaySettings)
    assert TEXT not in "".join(traceback.format_exception(problem.value))


@pytest.mark.parametrize("name", SETTINGS)
def test_the_control_api_refuses_the_locked_key(name):
    control = DATABASE | GITHUB
    assert load_settings(control, ControlSettings)
    with pytest.raises(ValidationError):
        load_settings(control | {name: SETTINGS[name]}, ControlSettings)


def test_without_kms_its_library_is_not_loaded():
    script = (
        "import sys; from backend.gateway import app, kms; "
        "from backend.shared.settings import GatewaySettings as S; "
        f"kms.decryption_key(S(database_url='postgresql://u@h/d', decryption_key={TEXT!r})); "
        "assert 'botocore' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=clean_env(), check=True)  # noqa: S603


def test_the_gateway_starts_with_kms_and_asks_once(pretend, database_url, app_user, capfd):
    ours = prepare(database_url, app_user)
    extra = SETTINGS | identity(pretend.address) | {"PRETEND_KMS": pretend.address}
    app = "backend.tests.pretend_gateway_kms:app"
    with running_app(app, 1, LLM_GATEWAY_DATABASE_URL=ours, **extra) as url:
        for _ in range(3):
            assert get_json(f"{url}/health") == {"status": "ok"}
    assert len(pretend.asked) == 1

    pretend.context = {}
    with (
        pytest.raises(RuntimeError, match="stopped early"),
        running_app(app, 1, LLM_GATEWAY_DATABASE_URL=ours, **extra),
    ):
        pass
    said = "".join(capfd.readouterr())
    assert "InvalidCiphertextException" in said
    assert not any(secret in said for secret in SECRETS)
