"""Every route needs login unless it says public. A bad setting stops startup."""

from pydantic import BaseModel, ConfigDict


class RouteSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    path: str
    public: bool = False


def build(routes: list[dict]) -> dict[str, dict[str, bool]]:
    settings = [RouteSettings.model_validate(route) for route in routes]
    return {
        s.path: {"needs_login": not s.public, "shown_as_protected": not s.public} for s in settings
    }
