"""Start both programs the way a server would."""

import urllib.error
from urllib.parse import urlsplit

import pytest

from experiments.common.processes import get_json, on_postgres, running_app

DISCONNECT = "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{name}'"
APPS = ["backend.control.app:app", "backend.gateway.app:app"]


@pytest.mark.parametrize("app", APPS)
@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"LLM_GATEWAY_DATABASE_URL": "not-a-database"},
        {"LLM_GATEWAY_DATABASE_URL": "postgresql://nobody@127.0.0.1:1/nothing"},
    ],
)
def test_a_wrong_setting_stops_startup(app, settings):
    with pytest.raises(RuntimeError, match="stopped early"), running_app(app, **settings):
        pass


@pytest.mark.parametrize("app", APPS)
def test_health_follows_the_database(app, postgres_server, database_url):
    with running_app(app, LLM_GATEWAY_DATABASE_URL=database_url) as url:
        assert get_json(f"{url}/health") == {"status": "ok"}

        # Cut this test's own database off, as if it had gone down.
        name = urlsplit(database_url).path[1:]
        assert name.startswith("llm_gateway_test_")
        on_postgres(postgres_server, f"ALTER DATABASE {name} ALLOW_CONNECTIONS false")
        on_postgres(postgres_server, DISCONNECT.format(name=name))
        with pytest.raises(urllib.error.HTTPError) as answer:
            get_json(f"{url}/health")
        assert answer.value.code == 503
