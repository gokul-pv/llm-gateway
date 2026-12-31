"""Settings come from environment variables that start with LLM_GATEWAY_.

A wrong, missing or misspelled setting stops the program at startup. In a real incident a
setting was read differently in two places and left a route open, so we read settings
once, here. See docs/security/lessons-from-incidents.md, case 5.
"""

import base64
import re
from collections.abc import Mapping
from typing import Annotated, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from backend.shared.keys import private_key_from_text, public_key_from_text

PREFIX = "LLM_GATEWAY_"
MAKE_KEYS = "make both halves with: python -m backend.shared.keys"
ADDRESS = (
    "must look like postgresql://user:password@host:port/database, "
    "with special characters in the password escaped (for example %2F for /)"
)
# Written exactly as a browser writes it in its Origin header, because we compare the two.
# Without encryption only on the developer's own computer.
PUBLIC_URL = re.compile(
    r"https://[a-z0-9][a-z0-9.-]*(:(?!443$)[0-9]{1,5})?"
    r"|http://(localhost|127\.0\.0\.1)(:(?!80$)[0-9]{1,5})?"
)
# No password can be in it, because the library may write the address into the log.
TRACES_URL = re.compile(r"https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?")

KMS_KEY = r"arn:aws:kms:[a-z0-9-]+:[0-9]{12}:key/[A-Za-z0-9-]+"


class Settings(BaseModel):
    # hide_input: an error message must not print a password.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    database_url: SecretStr
    # Telemetry: numbers and traces about how the program runs. Off unless set, see telemetry.py.
    metrics_port: Annotated[int, Field(ge=1, le=65535)] | None = None  # not the public port
    traces_url: str | None = None
    version: Annotated[str, Field(pattern=r"^[A-Za-z0-9._+-]{1,100}$")] = "unknown"

    @field_validator("traces_url")
    @classmethod
    def is_plain_address(cls, value: str) -> str:
        if not TRACES_URL.fullmatch(value):
            raise ValueError(
                "must look like http://jaeger.monitoring:4318: no password, no path and no slash "
                "at the end"
            )
        return value

    @field_validator("database_url", "app_database_url", check_fields=False)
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


class MigrationSettings(Settings):
    """Only for backend/migrations/run.py, which works as the owner of the tables."""

    app_database_url: SecretStr | None = None  # the programs' own, to make their user from it


class ControlSettings(Settings):
    """Only the control API has these. The last two belong to our app's registration at GitHub."""

    encryption_key: str  # the half that only locks, so it is no secret
    public_url: str
    gateway_url: str  # where apps send their calls. The page only shows it
    github_client_id: Annotated[str, Field(min_length=1)]
    github_client_secret: Annotated[SecretStr, Field(min_length=1)]

    @field_validator("public_url", "gateway_url")
    @classmethod
    def is_our_address(cls, value: str) -> str:
        if not PUBLIC_URL.fullmatch(value):
            raise ValueError(
                "must look like https://gateway.example.com: small letters, no path and no "
                "slash at the end. http:// is allowed for localhost and 127.0.0.1 only"
            )
        return value

    @field_validator("encryption_key")
    @classmethod
    def is_public_key(cls, value: str) -> str:
        try:
            public_key_from_text(value)
        except ValueError:
            raise ValueError(MAKE_KEYS) from None
        return value


class GatewaySettings(Settings):
    """Only the gateway has these. The control API refuses to start with one of them.

    The key that opens provider keys comes in exactly one of two ways: as it is, or locked by a key
    of AWS KMS. See backend/gateway/kms.py.
    """

    decryption_key: SecretStr | None = None
    locked_decryption_key: str | None = None
    kms_key: Annotated[str, Field(pattern=f"^{KMS_KEY}$")] | None = None

    @field_validator("decryption_key")
    @classmethod
    def is_private_key(cls, value: SecretStr) -> SecretStr:
        try:
            private_key_from_text(value.get_secret_value())
        except ValueError:
            raise ValueError(MAKE_KEYS) from None
        return value

    @field_validator("locked_decryption_key")
    @classmethod
    def is_base64(cls, value: str) -> str:
        try:
            locked = base64.b64decode(value, validate=True)
        except ValueError:
            raise ValueError("must be base64") from None
        # The length of a key as it is. Somebody may have put it here by mistake.
        if len(locked) <= 32:
            raise ValueError("too short for a locked key")
        return value

    @model_validator(mode="after")
    def one_way(self) -> Self:
        plain = self.decryption_key is not None
        locked = self.locked_decryption_key is not None
        if plain == locked or locked != (self.kms_key is not None):
            raise ValueError(
                "needs either LLM_GATEWAY_DECRYPTION_KEY, or both "
                "LLM_GATEWAY_LOCKED_DECRYPTION_KEY and LLM_GATEWAY_KMS_KEY"
            )
        return self


def load_settings[S: Settings](environment: Mapping[str, str], kind: type[S]) -> S:
    ours = {
        name.removeprefix(PREFIX).lower(): value
        for name, value in environment.items()
        if name.startswith(PREFIX)
    }
    return kind.model_validate(ours)
