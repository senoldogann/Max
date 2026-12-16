"""Capability-guarded request fields stay breaking without the capability.

The message bodies, the approval decision body and the schedule create body
refuse unknown fields, so an app may send ``reply_to`` (task 641),
``always_allow_site`` (task 246) or the schedule intent ``id`` (task 761)
only when the version answer advertises it. Each check plants the addition
against an engine from before the field shipped, built from the baseline,
so it holds whichever ``stable-*`` tag is newest: the newest tag today, and
``HEAD`` standing in for a tag cut after the fields shipped.
"""

import copy
import json

import pytest

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_baseline as _b
from support.api_compat import api_version_of, classify
from support.api_compat_gate import failures as _failures

#: The newest stable tag, and HEAD as the next one (stable-20261216 is cut
#: from a commit that already carries both fields).
_BASELINES = ("newest-stable", "HEAD")


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected a JSON object, got {value!r}"
    return value


def _schemas(schema: JsonObject) -> JsonObject:
    return _obj(_obj(schema["components"])["schemas"])


def _properties(schema: JsonObject, name: str) -> JsonObject:
    return _obj(_obj(_schemas(schema)[name])["properties"])


def _without(schema: JsonObject, fields: dict[str, tuple[str, ...]]) -> JsonObject:
    """``schema`` with each component's named fields gone, as an engine
    from before they shipped. A component the schema does not have is
    left alone: an older tag names some bodies differently (the PUT
    message body was ``MessageText`` before ``PutMessageBody``)."""
    older = copy.deepcopy(schema)
    for name, names in fields.items():
        if name not in _schemas(older):
            continue
        component = _obj(_schemas(older)[name])
        for field in names:
            _ = _obj(component["properties"]).pop(field, None)
        required = component.get("required")
        if isinstance(required, list):
            component["required"] = [item for item in required if item not in names]
    return older


def _before_reply_to(schema: JsonObject) -> JsonObject:
    older = _without(
        schema,
        {
            "CreateMessageBody": ("reply_to",),
            "PutMessageBody": ("reply_to",),
            "MessageOut": ("reply_to",),
            "VersionOut": ("reply_to",),
        },
    )
    for name in ("ReplyToBody", "ReplyToOut"):
        _ = _schemas(older).pop(name, None)
    return older


def _before_always_allow_site(schema: JsonObject) -> JsonObject:
    return _without(
        schema, {"DecisionBody": ("always_allow_site",), "VersionOut": ("always_allow_site",)}
    )


def _before_schedule_create_id(schema: JsonObject) -> JsonObject:
    return _without(schema, {"ScheduleCreate": ("id",), "VersionOut": ("schedule_create_id",)})


def _baseline(which: str) -> tuple[JsonObject, int]:
    return _b.baseline(_b.newest_stable_tag() if which == "newest-stable" else which)


def _head_without_capability(capability: str) -> JsonObject:
    parsed: JsonValue = json.loads((_b.REPO / "engine" / "openapi.json").read_text())
    head = _obj(parsed)
    _ = _properties(head, "VersionOut").pop(capability)
    return head


def _gate_failures(baseline: JsonObject, baseline_api: int, head: JsonObject) -> list[str]:
    differences = classify(baseline, head, frozenset())
    return _failures(differences, baseline_api, api_version_of(head))


@pytest.mark.parametrize("which", _BASELINES)
def test_reply_to_addition_remains_breaking_without_advertised_capability(which: str) -> None:
    """Task 641, against both baselines. Found by dot's audit of main
    d7a237a5 (task 736): planted on the raw newest tag, the check failed
    once that tag already carried ``reply_to``."""
    baseline, baseline_api = _baseline(which)
    failures = _gate_failures(
        _before_reply_to(baseline), baseline_api, _head_without_capability("reply_to")
    )
    for method in ("POST", "PUT"):
        assert any(
            method + " /v1/conversations" in issue and "reply_to" in issue for issue in failures
        ), failures


@pytest.mark.parametrize("which", _BASELINES)
def test_always_allow_site_addition_remains_breaking_without_advertised_capability(
    which: str,
) -> None:
    """Task 246, against both baselines. Found by dot's audit of main
    d7a237a5 (task 736): planted on the raw newest tag, the check failed
    once that tag already carried ``always_allow_site``."""
    baseline, baseline_api = _baseline(which)
    failures = _gate_failures(
        _before_always_allow_site(baseline),
        baseline_api,
        _head_without_capability("always_allow_site"),
    )
    assert any(
        "/v1/approvals/{approval_id}/decision" in issue and "always_allow_site" in issue
        for issue in failures
    ), failures


@pytest.mark.parametrize("which", _BASELINES)
def test_schedule_create_id_remains_breaking_without_advertised_capability(which: str) -> None:
    """Task 761, against both baselines: the schedule create refuses unknown
    fields, so an app may send the intent ``id`` only when the version answer
    advertises it."""
    baseline, baseline_api = _baseline(which)
    failures = _gate_failures(
        _before_schedule_create_id(baseline),
        baseline_api,
        _head_without_capability("schedule_create_id"),
    )
    assert any("POST /v1/schedules request.id" in issue for issue in failures), failures
