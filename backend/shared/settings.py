"""Settings come from environment variables that start with LLM_GATEWAY_.

A wrong, missing or misspelled setting stops the program at startup. In a real incident a
setting was read differently in two places and left a route open, so we read settings
once, here. See docs/security/lessons-from-incidents.md, case 5.
"""

from collections.abc import Mapping
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, SecretStr, field_validator

PREFIX = "LLM_GATEWAY_"
ADDRESS = (
    "must look like postgresql://user:password@host:port/database, "
    "with special characters in the password escaped (for example %2F for /)"
)


class Settings(BaseModel):
    # hide_input: an error message must not print a password.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    database_url: SecretStr

    @field_validator("database_url")
    @classmethod
    def is_postgres(cls, value: SecretStr) -> SecretStr:
        # Checked here, because the driver's own errors can print a part of the password.
        try:
            parts = urlsplit(value.get_secret_value())
            _ = parts.port  # reading it checks it
        except ValueError:
            raise ValueError(ADDRESS) from None
        database = parts.path.removeprefix("/")
        if parts.scheme != "postgresql" or parts.fragment or not database or "/" in database:
            raise ValueError(ADDRESS)
        return value


def load_settings(environment: Mapping[str, str]) -> Settings:
    ours = {
        name.removeprefix(PREFIX).lower(): value
        for name, value in environment.items()
        if name.startswith(PREFIX)
    }
    return Settings.model_validate(ours)
