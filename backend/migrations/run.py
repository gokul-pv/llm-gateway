"""Change the database: python -m backend.migrations.run upgrade head"""

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

from backend.shared.settings import Settings, load_settings


def config(database_url: str) -> Config:
    found = Config()
    found.set_main_option("script_location", str(Path(__file__).parent))
    # Not a main option: those treat "%" in a password as a special character.
    found.attributes["database_url"] = database_url
    return found


if __name__ == "__main__":
    steps = {"upgrade": command.upgrade, "downgrade": command.downgrade}
    if len(sys.argv) != 3 or sys.argv[1] not in steps:
        sys.exit("usage: python -m backend.migrations.run upgrade|downgrade REVISION")
    url = load_settings(os.environ, Settings).database_url.get_secret_value()
    steps[sys.argv[1]](config(url), sys.argv[2])
