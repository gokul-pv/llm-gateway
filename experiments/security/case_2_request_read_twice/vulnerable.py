"""The safety check and the handler read the same request in different ways."""

import json
from urllib.parse import parse_qsl

FORM = "application/x-www-form-urlencoded"


def handle(content_type: str, body: bytes) -> dict:
    # First reading: compares the content type exactly, so "Application/..." is missed.
    if content_type == FORM:
        seen = dict(parse_qsl(body.decode()))
    else:
        try:
            seen = json.loads(body)
        except ValueError:
            seen = {}  # the check now sees an empty request
    if "api_base" in seen:
        raise PermissionError("api_base is not allowed")

    # Second reading: ignores upper and lower case, so it does see the field.
    if content_type.lower() == FORM:
        return dict(parse_qsl(body.decode()))
    return json.loads(body)
