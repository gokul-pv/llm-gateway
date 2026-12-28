"""Two places read the same setting, and they disagree about the text "true"."""


def build(routes: list[dict]) -> dict[str, dict[str, bool]]:
    result = {}
    for route in routes:
        result[route["path"]] = {
            "needs_login": route.get("auth") is True,  # the text "true" is not True
            "shown_as_protected": bool(route.get("auth")),  # but it does count here
        }
    return result
