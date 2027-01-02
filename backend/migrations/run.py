"""Change the database, or let the programs' own user work in it.

python -m backend.migrations.run upgrade head
python -m backend.migrations.run user llm_gateway_app
python -m backend.migrations.run rights llm_gateway_app
python -m backend.migrations.run prices load
"""

import asyncio
import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

from backend.migrations.prices import load_prices
from backend.migrations.rights import give_rights, make_user
from backend.shared.settings import MigrationSettings, load_settings


def config(database_url: str) -> Config:
    found = Config()
    found.set_main_option("script_location", str(Path(__file__).parent))
    # Not a main option: those treat "%" in a password as a special character.
    found.attributes["database_url"] = database_url
    return found


if __name__ == "__main__":
    steps = {"upgrade": command.upgrade, "downgrade": command.downgrade}
    if len(sys.argv) != 3 or sys.argv[1] not in [*steps, "user", "rights", "prices"]:
        sys.exit("usage: run upgrade|downgrade REVISION | user USER | rights USER | prices load")
    settings = load_settings(os.environ, MigrationSettings)
    url = settings.database_url.get_secret_value()
    if sys.argv[1] == "user":
        if not settings.app_database_url:
            sys.exit("name the programs' own address in LLM_GATEWAY_APP_DATABASE_URL")
        asyncio.run(make_user(url, sys.argv[2], settings.app_database_url))
    elif sys.argv[1] == "rights":
        asyncio.run(give_rights(url, sys.argv[2]))
    elif sys.argv[1] == "prices":
        print(f"{asyncio.run(load_prices(url))} prices are in the database")
    else:
        steps[sys.argv[1]](config(url), sys.argv[2])
