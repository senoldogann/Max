"""Old-reader/new-reader check for ``push_notifier_running`` (task 952).

``push_notifier_running`` is one optional, nullable key added to the
``GET /v1/version`` response (``VersionOut``). Two readers can meet it:

- the stable app reading what this engine writes must ignore the new key;
- this app reading what an engine from before the key wrote must decode the
  version with the key absent, and fall back to ``push_available``.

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

_FIELD = "push_notifier_running"
_CARRIER = "VersionOut"


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected a JSON object, got {value!r}"
    return value


def _head() -> JsonObject:
    parsed: JsonValue = json.loads((_b.REPO / "engine" / "openapi.json").read_text("utf-8"))
    return _obj(parsed)


def _schemas(schema: JsonObject) -> JsonObject:
    return _obj(_obj(schema["components"])["schemas"])


def _before_push_notifier_running(schema: JsonObject) -> JsonObject:
    """``schema`` as an engine from before the key shipped wrote it."""
    older = copy.deepcopy(schema)
    component = _obj(_schemas(older)[_CARRIER])
    _ = _obj(component["properties"]).pop(_FIELD)
    return older


def test_the_new_key_is_optional_and_nullable_on_the_version_response() -> None:
    """A required ``push_notifier_running`` would fail the stable app's decode
    of the version response, and the new app's decode of an older engine's
    response; the key must be absent from ``required`` and nullable."""
    component = _obj(_schemas(_head())[_CARRIER])
    required = component.get("required", [])
    assert isinstance(required, list)
    assert _FIELD not in required
    field = _obj(_obj(component["properties"])[_FIELD])
    options = field["anyOf"]
    assert isinstance(options, list)
    kinds = [_obj(option).get("type") for option in options]
    assert "boolean" in kinds, kinds
    assert "null" in kinds, kinds


def test_stable_app_reads_what_the_new_engine_writes() -> None:
    """Old reader, new writer: the addition is compatible for the old app
    with the new engine (it ignores the unknown key)."""
    older = _before_push_notifier_running(_head())
    differences = [
        item
        for item in classify(older, _head(), frozenset(), _b.new_app_optional_fields())
        if _FIELD in item.detail
    ]
    assert differences, "removing push_notifier_running from the schema produced no difference"
    old_app = [item for item in differences if item.pair == OLD_APP]
    assert old_app, differences
    assert {item.verdict for item in old_app} == {"compatible"}, [i.line() for i in old_app]


def test_new_app_reads_what_the_older_engine_wrote() -> None:
    """New reader, old writer: the older engine never sends the key, so the
    new app must be compatible with its absence, and must list the field as
    one it decodes as optional (checked by MaxKit's OptionalResponseFieldsTests)."""
    older = _before_push_notifier_running(_head())
    optional = _b.new_app_optional_fields()
    differences = [
        item for item in classify(older, _head(), frozenset(), optional) if _FIELD in item.detail
    ]
    new_app = [item for item in differences if item.pair == NEW_APP]
    assert new_app, differences
    assert {item.verdict for item in new_app} == {"compatible"}, [i.line() for i in new_app]
    listed = sorted(field for field in optional if field.endswith(f".{_FIELD}"))
    assert any("/v1/version" in field for field in listed), listed
