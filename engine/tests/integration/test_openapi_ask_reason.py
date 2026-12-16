"""Old-reader/new-reader check for the approval ``ask_reason`` hint (task 916).

``ask_reason`` is one optional, nullable key added to the approval wire
shapes. Two readers can meet it:

- the stable app reading what this engine writes must ignore the new key;
- this app reading what an engine from before the key wrote must decode the
  approval with the key absent.

The older engine is HEAD's own schema with the key removed, so the check
holds whichever ``stable-*`` tag is newest, including one cut after the key
shipped (then the tag no longer differs and a tag-based check would pass
without testing anything).
"""

import copy
import json

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_baseline as _b
from support.api_compat import NEW_APP, OLD_APP, classify

_FIELD = "ask_reason"


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected a JSON object, got {value!r}"
    return value


def _head() -> JsonObject:
    parsed: JsonValue = json.loads((_b.REPO / "engine" / "openapi.json").read_text("utf-8"))
    return _obj(parsed)


def _schemas(schema: JsonObject) -> JsonObject:
    return _obj(_obj(schema["components"])["schemas"])


def _carriers(schema: JsonObject) -> list[str]:
    """Component schemas that declare the ``ask_reason`` property."""
    return sorted(
        name
        for name, component in _schemas(schema).items()
        if _FIELD in _obj(_obj(component).get("properties", {}))
    )


def _before_ask_reason(schema: JsonObject) -> JsonObject:
    """``schema`` as an engine from before the key shipped wrote it."""
    older = copy.deepcopy(schema)
    for name in _carriers(older):
        component = _obj(_schemas(older)[name])
        _ = _obj(component["properties"]).pop(_FIELD)
    return older


def test_the_new_key_is_optional_on_every_approval_shape() -> None:
    """A required ``ask_reason`` would make the stable app's decode of a
    response fail and the new app's decode of an older engine's response
    fail; the key must be absent from ``required`` and nullable."""
    head = _head()
    carriers = _carriers(head)
    assert len(carriers) >= 2, carriers
    for name in carriers:
        component = _obj(_schemas(head)[name])
        required = component.get("required", [])
        assert isinstance(required, list)
        assert _FIELD not in required, name
        field = _obj(_obj(component["properties"])[_FIELD])
        options = field["anyOf"]
        assert isinstance(options, list), name
        kinds = [_obj(option).get("type") for option in options]
        assert "null" in kinds, (name, kinds)


def test_stable_app_reads_what_the_new_engine_writes() -> None:
    """Old reader, new writer: every ``ask_reason`` addition is compatible
    for the old app with the new engine (it ignores the unknown key)."""
    older = _before_ask_reason(_head())
    differences = [
        item
        for item in classify(older, _head(), frozenset(), _b.new_app_optional_fields())
        if _FIELD in item.detail
    ]
    assert differences, "removing ask_reason from the schema produced no difference"
    old_app = [item for item in differences if item.pair == OLD_APP]
    assert old_app, differences
    assert {item.verdict for item in old_app} == {"compatible"}, [i.line() for i in old_app]


def test_new_app_reads_what_the_older_engine_wrote() -> None:
    """New reader, old writer: the older engine never sends the key, so the
    new app must be compatible with its absence, and must list the field as
    one it decodes as optional (checked by MaxKit's OptionalResponseFieldsTests)."""
    older = _before_ask_reason(_head())
    optional = _b.new_app_optional_fields()
    differences = [
        item for item in classify(older, _head(), frozenset(), optional) if _FIELD in item.detail
    ]
    new_app = [item for item in differences if item.pair == NEW_APP]
    assert new_app, differences
    assert {item.verdict for item in new_app} == {"compatible"}, [i.line() for i in new_app]
    listed = sorted(field for field in optional if field.endswith(f".{_FIELD}"))
    assert any("/v1/approvals" in field for field in listed), listed
