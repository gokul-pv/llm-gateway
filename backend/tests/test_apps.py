"""Start both programs the way a server would."""

import urllib.error
from urllib.parse import urlsplit

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from backend.shared.keys import private_key_text, public_key_text
from backend.tests.database import prepare
from experiments.common.processes import get_json, on_postgres, running_app

DISCONNECT = "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{name}'"
PRIVATE_KEY = X25519PrivateKey.generate()
KEY = {"LLM_GATEWAY_DECRYPTION_KEY": private_key_text(PRIVATE_KEY)}
GITHUB = {
    "LLM_GATEWAY_ENCRYPTION_KEY": public_key_text(PRIVATE_KEY.public_key()),
    "LLM_GATEWAY_PUBLIC_URL": "https://gateway.example.com",
    "LLM_GATEWAY_GATEWAY_URL": "https://api.example.com",
    "LLM_GATEWAY_GITHUB_CLIENT_ID": "fake-id",
    "LLM_GATEWAY_GITHUB_CLIENT_SECRET": "fake-secret",
}
APPS = [("backend.control.app:app", GITHUB), ("backend.gateway.app:app", KEY)]


@pytest.mark.parametrize(("app", "extra"), APPS)
@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"LLM_GATEWAY_DATABASE_URL": "not-a-database"},
        {"LLM_GATEWAY_DATABASE_URL": "postgresql://nobody@127.0.0.1:1/nothing"},
    ],
)
def test_a_wrong_setting_stops_startup(app, extra, settings):
    with pytest.raises(RuntimeError, match="stopped early"), running_app(app, **extra, **settings):
        pass


@pytest.mark.parametrize(("app", "extra"), APPS)
def test_health_follows_the_database(app, extra, postgres_server, database_url, app_user):
    ours = prepare(database_url, app_user)
    with running_app(app, LLM_GATEWAY_DATABASE_URL=ours, **extra) as url:
        assert get_json(f"{url}/health") == {"status": "ok"}

        # Cut this test's own database off, as if it had gone down.
        name = urlsplit(database_url).path[1:]
        assert name.startswith("llm_gateway_test_")
        on_postgres(postgres_server, f"ALTER DATABASE {name} ALLOW_CONNECTIONS false")
        on_postgres(postgres_server, DISCONNECT.format(name=name))
        with pytest.raises(urllib.error.HTTPError) as answer:
            get_json(f"{url}/health")
        assert answer.value.code == 503
