"""How large a JSON schema becomes when a provider writes its references out.

A schema can define a part once and use it many times. Gemini bills the part each time. The models
in experiments/tokens do not, but not every provider says what it does, so we count it for all.
Parts that use each other twice grow so fast that a few hundred bytes stand for billions, so we
only add sizes up and never build the result.
"""

import re

from pydantic import JsonValue

from backend.gateway.errors import Refusal
from backend.gateway.request import as_json

REFERENCE = re.compile(r"#/(\$defs|definitions)/([^/~%]+)")
# Other ways to name a part or to point at one. We could count them wrongly, so we refuse them.
NOT_COUNTED = ("$id", "$anchor", "$dynamicAnchor", "$dynamicRef", "$recursiveRef")
MOST_BYTES = 10_000_000  # more than any model reads
MOST_STEPS = 100  # from one part to the next


def references(value: JsonValue, field: str, strict: bool) -> list[str]:
    """Each use of a part. A property that is only called "$ref" has a schema there, not a text."""
    found = []
    waiting = [value]
    while waiting:
        now = waiting.pop()
        if isinstance(now, dict):
            for name, inner in now.items():
                if isinstance(inner, dict | list):
                    waiting.append(inner)
                elif isinstance(inner, str) and name == "$ref":
                    found.append(inner)
                elif isinstance(inner, str) and name in NOT_COUNTED and strict:
                    raise refused(field, f'"{name}" is not supported in a schema.')
        elif isinstance(now, list):
            waiting += [inner for inner in now if isinstance(inner, dict | list)]
    return found


def refused(field: str, why: str) -> Refusal:
    return Refusal(400, "invalid_request", f"{field}: {why}", param=field)


def added_by_references(schema: dict[str, JsonValue], field: str, strict: bool = True) -> int:
    """The bytes that a provider adds when it puts each part in the place of its reference.

    Not strict: a reference that we cannot follow counts nothing instead of being refused. One that
    leads back to itself has no end, so no provider can write it out.
    """
    sizes: dict[str, int] = {}
    open_parts: set[str] = set()

    def added(value: JsonValue) -> int:
        total = 0
        for reference in references(value, field, strict):
            total += size(reference)
            if total > MOST_BYTES:
                raise refused(field, "The schema is too large with its references written out.")
        return total

    def size(reference: str) -> int:
        if reference in sizes:
            return sizes[reference]
        if reference in open_parts:
            if not strict:
                return 0
            raise refused(field, "A schema that refers to itself is not supported.")
        if len(open_parts) == MOST_STEPS:
            raise refused(field, "Too many references inside references.")
        match = REFERENCE.fullmatch(reference)
        parts = schema.get(match[1]) if match else None
        part = parts.get(match[2]) if match and isinstance(parts, dict) else None
        if not isinstance(part, dict):
            if not strict:
                return 0
            raise refused(field, 'A "$ref" must name a part of the same schema: "#/$defs/<name>".')
        open_parts.add(reference)
        sizes[reference] = len(as_json(part)) + added(part)
        open_parts.remove(reference)
        return sizes[reference]

    return added(schema)
