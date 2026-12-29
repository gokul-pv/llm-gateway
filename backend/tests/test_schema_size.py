"""How large a schema becomes with its references written out, and which schemas we refuse."""

import json
import time
from unittest.mock import Mock

import pytest

from backend.gateway import schema_size
from backend.gateway.errors import Refusal
from backend.gateway.gemini import most_input, to_gemini
from backend.gateway.providers import PROVIDERS
from backend.gateway.request import as_json, read_request
from backend.gateway.schema_size import MOST_BYTES, added_by_references
from backend.tests.openai_requests import JOURNEY, STATION


def ref(name: str) -> dict:
    return {"$ref": f"#/$defs/{name}"}


def doubling(parts: int) -> dict:
    """Each part uses the next one twice."""
    found = {f"p{n}": {"anyOf": [ref(f"p{n + 1}")] * 2} for n in range(parts)}
    return ref("p0") | {"$defs": found | {f"p{parts}": {"type": "string"}}}


def added(schema: dict) -> int:
    return added_by_references(schema, "response_format")


def test_a_part_counts_each_time_it_is_used():
    assert added({"type": "object", "properties": {"a": {"type": "string"}}}) == 0
    assert added(JOURNEY) == 25 * len(as_json(STATION))
    older = {"definitions": {"a": {}}, "items": {"$ref": "#/definitions/a"}}
    assert added(older) == len("{}")


def test_each_part_is_measured_only_once(monkeypatch):
    measure = Mock(return_value=b"{}")
    monkeypatch.setattr(schema_size, "as_json", measure)
    added(doubling(10))
    assert measure.call_count == 11


def test_references_inside_references_multiply():
    small, large = added(doubling(5)), added(doubling(10))
    assert small > 2**5 * len('{"type": "string"}')
    assert large > 2**5 * small / 2


@pytest.mark.parametrize(
    "schema",
    [
        doubling(60),  # 2**60 strings in about 5,000 bytes
        # Each part uses all later ones.
        {
            "$defs": {
                f"p{n}": {"anyOf": [ref(f"p{m}") for m in range(n + 1, 90)]} for n in range(90)
            }
        },
        # A long row in both directions: one is deep, the other is found part by part.
        {"$defs": {f"p{n}": ref(f"p{n + 1}") for n in range(30_000)} | {"p30000": {}}},
        {
            "$defs": {"p0": {}}
            | {f"p{n}": {"anyOf": [ref(f"p{n - 1}")] * 2} for n in range(1, 20_000)}
        },
        # One large part, used often.
        {"anyOf": [ref("p")] * 50_000, "$defs": {"p": {"description": "x" * 500_000}}},
    ],
    ids=["doubling", "all-later-parts", "deep-row", "doubling-row", "large-part"],
)
def test_a_hostile_schema_is_refused_quickly(schema):
    assert len(json.dumps(schema)) < 2 * 1024 * 1024  # it would pass the limit of the gateway
    start = time.process_time()
    with pytest.raises(Refusal) as problem:
        added(schema)
    assert problem.value.status == 400
    assert time.process_time() - start < 1  # it needs a few hundredths


def test_many_small_values_are_counted_quickly():
    start = time.process_time()
    assert added({"enum": [[]] * 500_000}) == 0
    assert time.process_time() - start < 1


@pytest.mark.parametrize(
    "schema",
    [
        ref("a") | {"$defs": {"a": ref("a")}},
        ref("a") | {"$defs": {"a": {"items": ref("b")}, "b": {"items": ref("a")}}},
        {"$defs": {"never_used": {"items": ref("never_used")}}},
    ],
)
def test_a_schema_that_refers_to_itself_is_refused(schema):
    with pytest.raises(Refusal, match="refers to itself"):
        added(schema)


@pytest.mark.parametrize(
    "reference",
    [
        *("#", "", "#/$defs/missing", "#/$defs", "#/$defs/", "#/properties/a", "a", "#a"),
        *("https://example.com/s.json", "other.json#/$defs/a", "#/$defs/a/items", "#/$defs/a%62"),
        *("#/$defs/a~1b", "#/$defs/a\\n", "#/$defs/text"),
    ],
)
def test_a_reference_that_we_cannot_count_is_refused(reference):
    parts = {"a": {"items": {}}, "a~1b": {}, "a%62": {}, "a/items": {}, "text": "no schema"}
    with pytest.raises(Refusal, match="must name a part"):
        added({"properties": {"a": {}}, "items": {"$ref": reference}, "$defs": parts})


@pytest.mark.parametrize(
    "name", ["$id", "$anchor", "$dynamicAnchor", "$dynamicRef", "$recursiveRef"]
)
def test_other_ways_to_name_a_part_are_refused(name):
    with pytest.raises(Refusal, match="not supported in a schema"):
        added({"properties": {"a": {name: "#a"}}})


def test_a_property_may_have_the_name_of_a_reference():
    names = {"$ref": {"type": "string"}, "$id": {"type": "string"}, "$anchor": True}
    assert added({"type": "object", "properties": names, "required": ["$ref"]}) == 0


def request(**more: object) -> dict:
    return {"model": "gemini/m", "messages": [{"role": "user", "content": "x"}]} | more


def limit(body: dict) -> int:
    asked = read_request(json.dumps(body).encode())
    return most_input(asked, to_gemini(asked, "m"))


def with_tool(parameters: dict) -> dict:
    function = {"name": "f", "parameters": parameters}
    return request(tools=[{"type": "function", "function": function}])


def test_the_parameters_of_tools_count_in_the_same_way():
    body = with_tool(JOURNEY)
    sent = len(to_gemini(read_request(json.dumps(body).encode()), "m"))
    assert limit(body) == sent + 25 * len(as_json(STATION))
    with pytest.raises(Refusal, match="refers to itself") as problem:
        limit(with_tool({"$defs": {"a": ref("a")}}))
    assert problem.value.body["error"]["param"] == "tools"


def test_json_without_a_schema_has_hidden_text_too():
    plain, as_text = limit(request()), limit(request(response_format={"type": "text"}))
    assert plain == as_text
    assert limit(request(response_format={"type": "json_object"})) > plain + 500


def test_the_largest_size_is_more_than_any_model_reads():
    assert MOST_BYTES >= 5 * 1024 * 1024


COMPATIBLE = [name for name, speaks in PROVIDERS.items() if name != "gemini"]


@pytest.mark.parametrize("provider", COMPATIBLE)
def test_references_count_for_every_provider(provider):
    def most(body: dict) -> int:
        asked = read_request(json.dumps(body).encode())
        speaks = PROVIDERS[provider]
        return speaks.most_input(asked, sent := speaks.request(asked, "m", None)) - len(sent)

    assert most(request()) == 0
    assert most(with_tool(JOURNEY)) == 25 * len(as_json(STATION))
    with pytest.raises(Refusal, match="too large"):
        most(with_tool(doubling(60)))
    if provider != "nvidia":  # it has no such field
        schema = {"type": "json_schema", "json_schema": {"name": "s", "schema": JOURNEY}}
        assert most(request(response_format=schema)) == 25 * len(as_json(STATION))


@pytest.mark.parametrize(
    "schema",
    [
        {"properties": {"next": {"$ref": "#"}}},  # OpenAI's documents show such a schema
        {"$defs": {"a": {"items": ref("a")}}, "items": ref("a")},
        {"properties": {"a": {}, "b": {"$ref": "#/properties/a"}}},  # some libraries write this
        {"$id": "https://example.com/s.json"},
    ],
)
def test_a_reference_that_we_cannot_follow_is_no_reason_to_refuse(schema):
    assert 0 <= added_by_references(schema, "tools", strict=False) < 100
