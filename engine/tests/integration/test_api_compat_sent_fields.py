"""Planted always-sent response fields against the real baseline (task 530).

Found by the board: ``engine/openapi.json`` marked a response field
required only when it had no default, so ``ScheduleOut`` left out six
fields the engine always sends and the Swift ``Schedule`` requires, and
a field added with a default read as compatible for the new app with
the old engine. Each plant goes through the real chain: a pydantic
model field declared with a default, its published schema, then the
gate against the newest stable tag with this checkout's
``engine/openapi.json`` as HEAD.
"""

import copy
import json

from pydantic import Field

from maxd.api.responses import VersionOut
from maxd.json_types import JsonObject, JsonValue
from support import api_compat_baseline as _b
from support import api_compat_exceptions as _x
from support import api_compat_guarded as _g
from support.api_compat import api_version_of, classify

_FLAG = "GET /v1/version response 200.planted_flag"


class _VersionWithFlag(VersionOut):
    planted_flag: bool = False


class _VersionWithOmitted(VersionOut):
    planted_omitted: str | None = Field(default=None, exclude_if=lambda value: value is None)


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected a JSON object, got {value!r}"
    return value


def _head() -> JsonObject:
    text = (_b.REPO / "engine/openapi.json").read_text(encoding="utf-8")
    return _obj(json.loads(text))


def _with_version(head: JsonObject, model: type[VersionOut], field: str) -> JsonObject:
    """HEAD with the model's new ``field`` and its ``required`` in ``VersionOut``."""
    planted = copy.deepcopy(head)
    generated = model.model_json_schema(mode="serialization")
    version = _obj(_obj(_obj(planted["components"])["schemas"])["VersionOut"])
    _obj(version["properties"])[field] = generated["properties"][field]
    version["required"] = generated["required"]
    return planted


def _failures(head: JsonObject, optional: frozenset[str]) -> list[str]:
    """The gate's failing lines for ``head``, the plant's ``optional``
    entries on top of the checkout's own list: HEAD's real fields that
    MaxKit lists (main's ``details[].kind``, ``failure.can_resume``,
    the activity ``refusal``), its guarded routes and the breaking
    differences the lead accepted against this tag (task 561)
    must not read as the plant's lines."""
    tag = _b.newest_stable_tag()
    baseline, baseline_api = _b.baseline(tag)
    listed = _b.new_app_optional_fields() | optional
    differences = classify(
        baseline,
        head,
        _b.open_fields(tag),
        listed,
        guards=_b.guards(tag, baseline, head),
    )
    differences = _x.excuse(differences, tag, _x.load(_b.REPO))
    head_api = api_version_of(head)
    bumped = head_api is not None and head_api > baseline_api
    return [
        item.line()
        for item in differences
        if item.verdict == "unclassified" or (item.verdict == "breaking" and not bumped)
    ]


def test_pin_request_field_needs_the_new_feature() -> None:
    """Task 462: without the advertised feature the old engine rejects a pin."""
    head = _head()
    baseline = copy.deepcopy(head)
    schemas = _obj(_obj(baseline["components"])["schemas"])
    _ = _obj(_obj(schemas["ConversationPatchBody"])["properties"]).pop("pinned")
    name = "PATCH /v1/conversations/{conversation_id} request.pinned"
    unguarded = classify(baseline, head, frozenset())
    assert any(item.verdict == "breaking" and name in item.detail for item in unguarded)
    feature = _g.Capabilities(features=frozenset({"conversation_pinning"}))
    guarded = classify(baseline, head, frozenset(), guards=_g.Guards(head=feature))
    assert any(item.detail == f"{name}: capability-gated field added" for item in guarded)
    assert not any(item.verdict == "breaking" and name in item.detail for item in guarded)


def test_a_defaulted_field_added_fails_the_new_app_with_the_old_engine() -> None:
    head = _with_version(_head(), _VersionWithFlag, "planted_flag")
    assert _failures(head, frozenset()) == [
        f"breaking (new_app_old_engine): {_FLAG}: field added (required)"
    ]


def test_a_capability_flag_the_new_app_reads_as_optional_passes() -> None:
    head = _with_version(_head(), _VersionWithFlag, "planted_flag")
    assert _failures(head, frozenset({_FLAG})) == []


def test_a_field_the_engine_may_omit_stays_compatible() -> None:
    """``exclude_if`` keeps a field optional: even this engine omits it,
    so the new app must already read it as optional."""
    head = _with_version(_head(), _VersionWithOmitted, "planted_omitted")
    assert _failures(head, frozenset()) == []


def test_an_omitted_field_made_required_is_breaking() -> None:
    """Review of task 530, finding 1: a blanket "optional to required is
    no change" rule let this through. ``MessageOut.run_id`` is
    ``exclude_if`` at the tag, so the old engine omits it; HEAD
    claiming it is always sent must fail for the new app, on every
    route that answers a message."""
    head = _head()
    message = _obj(_obj(_obj(head["components"])["schemas"])["MessageOut"])
    required = message["required"]
    assert isinstance(required, list)
    assert "run_id" not in required
    required.append("run_id")
    failures = _failures(head, frozenset())
    assert failures
    assert all(
        line.startswith("breaking (new_app_old_engine): ")
        and line.endswith(".run_id: became required")
        for line in failures
    ), failures
