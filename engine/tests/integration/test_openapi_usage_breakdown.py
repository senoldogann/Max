"""The usage token breakdown is readable by the stable app and the stable
engine's usage events are readable by this build (task 837, PR #1115).

The stable side is the newest ``stable-*`` tag's own committed
``engine/openapi.json``, not a copy kept here, so the test follows the
build installed on the owner's devices.
"""

import json
from pathlib import Path
from typing import cast

from maxd.api.responses import UsageEvent, run_event_from_json
from maxd.json_types import JsonObject
from support import api_compat_baseline as _b

_BREAKDOWN = ("fresh_input_tokens", "cache_read_tokens", "cache_creation_tokens", "num_turns")


def _usage_schema(schema: JsonObject) -> JsonObject:
    components = cast(JsonObject, cast(JsonObject, schema["components"])["schemas"])
    return cast(JsonObject, components["UsageEvent"])


def _required(schema: JsonObject) -> set[str]:
    return set(cast(list[str], schema["required"]))


def _properties(schema: JsonObject) -> JsonObject:
    return cast(JsonObject, schema["properties"])


def _head_usage() -> JsonObject:
    committed = json.loads((Path(__file__).parents[2] / "openapi.json").read_text(encoding="utf-8"))
    return _usage_schema(cast(JsonObject, committed))


def test_the_stable_app_still_reads_every_field_the_new_engine_sends() -> None:
    """New engine, stable app: the stable reader requires its own fields
    only and ignores keys it does not know, so the new engine must keep
    each stable field with the same shape and must not require the new
    ones."""
    stable_schema, _api = _b.baseline(_b.newest_stable_tag())
    stable = _usage_schema(stable_schema)
    head = _head_usage()
    assert stable.get("additionalProperties") is not False, (
        "the stable reader rejects unknown keys; the breakdown fields would break it"
    )
    for name, definition in _properties(stable).items():
        assert _properties(head).get(name) == definition, f"{name} changed shape since stable"
    assert _required(head) == _required(stable)
    assert not set(_BREAKDOWN) & _required(head)
    assert set(_BREAKDOWN) <= set(_properties(head))


def test_this_build_reads_the_usage_event_the_stable_engine_wrote() -> None:
    """Stable engine, new app and a stored run log: a payload made only of
    the stable schema's required keys, as the stable engine wrote it,
    parses and leaves the breakdown unset and out of the serialised
    event."""
    stable_schema, _api = _b.baseline(_b.newest_stable_tag())
    stable_required = _required(_usage_schema(stable_schema))
    payload: JsonObject = {"type": "usage", "input_tokens": 7, "output_tokens": 3}
    assert set(payload) == stable_required
    event = run_event_from_json(payload)
    assert isinstance(event, UsageEvent)
    assert all(getattr(event, name) is None for name in _BREAKDOWN)
    assert event.model_dump(mode="json") == payload
