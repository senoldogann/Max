"""The contract gate's guarded-route rule, planted on the real baseline (task 526).

PR #245 added ``GET /v1/conversations/{conversation_id}/change`` with its
capability on ``GET /v1/version``, and its app called the route only when
the engine reported it, so the pair was safe; the gate could not tell such
a route from one the app calls unguarded. Each test plants a route on a copy
of the newest stable tag's schema and runs the gate's own verdict over it,
so the rule holds in the real shape, not only in toy schemas.
"""

import copy

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_baseline as _b
from support import api_compat_guarded as _g
from support.api_compat import NEW_APP, OLD_APP, api_version_of, classify
from support.api_compat_gate import failures

_ROUTE = "GET /v1/planted"


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected a JSON object, got {value!r}"
    return value


def _planted() -> tuple[JsonObject, int, JsonObject]:
    """The baseline, its API version, and a copy as HEAD with one added route."""
    baseline, baseline_api = _b.baseline(_b.newest_stable_tag())
    head = copy.deepcopy(baseline)
    _obj(head.setdefault("info", {}))["x-max-api-version"] = baseline_api
    _obj(head["paths"])["/v1/planted"] = {"get": {"responses": {}}}
    return baseline, baseline_api, head


def _plant_field(head: JsonObject, name: str, schema: JsonObject) -> None:
    """A field on HEAD's version answer, with a default so it is not required."""
    body = _obj(_obj(_obj(_obj(head["paths"])["/v1/version"])["get"])["responses"])["200"]
    reference = _obj(_obj(_obj(_obj(body)["content"])["application/json"])["schema"])["$ref"]
    assert isinstance(reference, str)
    component = _obj(_obj(_obj(head["components"])["schemas"])[reference.rsplit("/", 1)[1]])
    _obj(component["properties"])[name] = schema


def _gate(
    baseline: JsonObject,
    baseline_api: int,
    head: JsonObject,
    entries: dict[str, str],
    extra_features: frozenset[str] = frozenset(),
) -> list[str]:
    tag = _b.newest_stable_tag()
    guards = _g.Guards(
        entries,
        _g.capabilities(head, _b.baseline_features(tag, baseline) | extra_features),
        _g.capabilities(baseline, _b.baseline_features(tag, baseline)),
    )
    differences = classify(baseline, head, frozenset(), guards=guards)
    return failures(differences, baseline_api, api_version_of(head))


def test_a_guarded_added_route_passes() -> None:
    baseline, baseline_api, head = _planted()
    _plant_field(head, "planted_capability", {"type": "boolean", "default": True})
    assert _gate(baseline, baseline_api, head, {_ROUTE: "planted_capability"}) == []


def test_a_route_behind_a_new_features_name_passes() -> None:
    baseline, baseline_api, head = _planted()
    entries = {_ROUTE: "planted_feature"}
    assert _gate(baseline, baseline_api, head, entries, frozenset({"planted_feature"})) == []


def test_the_same_route_with_no_entry_fails() -> None:
    baseline, baseline_api, head = _planted()
    _plant_field(head, "planted_capability", {"type": "boolean", "default": True})
    red = _gate(baseline, baseline_api, head, {})
    assert any(
        f"({NEW_APP}): {_ROUTE}: route added, not listed in guarded-routes.json" in failure
        for failure in red
    ), red


def test_an_entry_whose_capability_the_baseline_already_reports_fails() -> None:
    """A boolean the old engine already has (``chat_queue``) and a feature
    name it already lists (``message_edit``): it would say yes and answer
    the route with a 404."""
    baseline, baseline_api, head = _planted()
    for capability in ("chat_queue", "message_edit"):
        red = _gate(baseline, baseline_api, head, {_ROUTE: capability})
        assert any("which the baseline engine already reports" in f for f in red), red


def test_an_entry_naming_no_boolean_on_the_version_answer_fails() -> None:
    """A new string field, a nullable boolean and a name that is nowhere."""
    baseline, baseline_api, head = _planted()
    _plant_field(head, "planted_text", {"type": "string", "default": ""})
    _plant_field(
        head, "planted_maybe", {"anyOf": [{"type": "boolean"}, {"type": "null"}], "default": None}
    )
    for capability in ("planted_text", "planted_maybe", "planted_nowhere"):
        red = _gate(baseline, baseline_api, head, {_ROUTE: capability})
        assert any("neither a boolean nor a features name" in f for f in red), (capability, red)


def test_the_old_app_pair_is_compatible_whatever_the_list_says() -> None:
    baseline, _api, head = _planted()
    for entries in ({}, {_ROUTE: "planted_nowhere"}):
        guards = _g.Guards(entries)
        added = [
            d for d in classify(baseline, head, frozenset(), guards=guards) if _ROUTE in d.detail
        ]
        assert [d.verdict for d in added if d.pair == OLD_APP] == ["compatible"], added


def test_an_added_route_no_app_calls_passes() -> None:
    """PR #530: ``POST /v1/runs/{run_id}/resume`` is served and never called."""
    baseline, baseline_api, head = _planted()
    tag = _b.newest_stable_tag()
    features = _b.baseline_features(tag, baseline)
    called = _g.Guards({}, _g.capabilities(head, features), _g.capabilities(baseline, features))
    not_called = _g.Guards(
        {},
        _g.capabilities(head, features),
        _g.capabilities(baseline, features),
        frozenset({_ROUTE}),
    )
    assert (
        failures(
            classify(baseline, head, frozenset(), guards=not_called), baseline_api, baseline_api
        )
        == []
    )
    assert (
        failures(classify(baseline, head, frozenset(), guards=called), baseline_api, baseline_api)
        != []
    )
