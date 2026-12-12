"""Unit tests: the contract classifier, per class in both directions.

Task 365 part 1. Each case builds two tiny schemas and pins the
verdict for the old app with the new engine and the new app with the
old engine, because one bump covers both pairs.
"""

from typing import Any

from support.api_compat import NEW_APP, OLD_APP, classify


def _schema(paths: dict[str, Any], components: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "info": {"title": "Max engine", "version": "0.1.0"},
        "paths": paths,
        "components": {"schemas": components or {}},
    }


def _operation(
    response: dict[str, Any] | None = None,
    request: dict[str, Any] | None = None,
    parameters: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    operation: dict[str, Any] = {
        "responses": {
            "200": {
                "description": "ok",
                "content": {"application/json": {"schema": response or {"type": "object"}}},
            }
        }
    }
    if request is not None:
        operation["requestBody"] = {"content": {"application/json": {"schema": request}}}
    if parameters is not None:
        operation["parameters"] = parameters
    return operation


def _verdicts(
    baseline: dict[str, Any],
    head: dict[str, Any],
    open_fields: frozenset[str] = frozenset(),
) -> dict[str, set[str]]:
    verdicts: dict[str, set[str]] = {OLD_APP: set(), NEW_APP: set()}
    for difference in classify(baseline, head, open_fields):
        verdicts[difference.pair].add(difference.verdict)
    return verdicts


def _object(
    properties: dict[str, Any], required: list[str] | None = None, **extra: Any
) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required if required is not None else sorted(properties),
        **extra,
    }


def _one(response: dict[str, Any]) -> dict[str, Any]:
    return _schema({"/v1/things": {"get": _operation(response=response)}})


def test_a_removed_route_breaks_the_old_app_and_an_added_one_the_new() -> None:
    base = _schema({"/v1/old": {"get": _operation()}})
    head = _schema({"/v1/new": {"get": _operation()}})
    verdicts = _verdicts(base, head)
    assert verdicts[OLD_APP] == {"breaking", "compatible"}
    assert verdicts[NEW_APP] == {"breaking", "compatible"}


def test_a_renamed_component_with_the_same_fields_is_noise() -> None:
    """The ScheduleSpec -> ScheduleCreate case: never compare by name."""
    fields = {"name": {"type": "string"}}
    base = _schema(
        {"/v1/things": {"post": _operation(request={"$ref": "#/components/schemas/Spec"})}},
        {"Spec": _object(fields, additionalProperties=False)},
    )
    head = _schema(
        {"/v1/things": {"post": _operation(request={"$ref": "#/components/schemas/Create"})}},
        {"Create": _object(fields, additionalProperties=False)},
    )
    assert classify(base, head) == []


def test_response_field_added_required_breaks_only_the_new_app() -> None:
    base = _one(_object({"name": {"type": "string"}}))
    head = _one(_object({"name": {"type": "string"}, "extra": {"type": "string"}}))
    assert _verdicts(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_response_field_removed_breaks_only_the_old_app() -> None:
    base = _one(_object({"name": {"type": "string"}, "extra": {"type": "string"}}))
    head = _one(_object({"name": {"type": "string"}}))
    assert _verdicts(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_request_field_added_breaks_the_new_app_when_the_old_forbids_unknown() -> None:
    """The schedule proof case."""
    base = _schema(
        {
            "/v1/things": {
                "post": _operation(
                    request=_object({"name": {"type": "string"}}, additionalProperties=False)
                )
            }
        }
    )
    head = _schema(
        {
            "/v1/things": {
                "post": _operation(
                    request=_object(
                        {"name": {"type": "string"}, "proof": {"type": "string"}},
                        required=["name"],
                        additionalProperties=False,
                    )
                )
            }
        }
    )
    assert _verdicts(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_request_field_added_required_breaks_the_old_app() -> None:
    base = _schema(
        {"/v1/things": {"post": _operation(request=_object({"name": {"type": "string"}}))}}
    )
    head = _schema(
        {
            "/v1/things": {
                "post": _operation(
                    request=_object({"name": {"type": "string"}, "proof": {"type": "string"}})
                )
            }
        }
    )
    assert _verdicts(base, head)[OLD_APP] == {"breaking"}


def test_a_new_response_value_breaks_the_old_app_unless_it_reads_openly() -> None:
    """The read_memory case, and the open-fields list that excuses it."""
    base = _one(_object({"kind": {"type": "string", "enum": ["a"]}}))
    head = _one(_object({"kind": {"type": "string", "enum": ["a", "b"]}}))
    assert _verdicts(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    open_fields = frozenset({"GET /v1/things response 200.kind"})
    assert _verdicts(base, head, open_fields) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"compatible"},
    }


def test_a_removed_response_value_breaks_the_new_app() -> None:
    base = _one(_object({"kind": {"type": "string", "enum": ["a", "b"]}}))
    head = _one(_object({"kind": {"type": "string", "enum": ["a"]}}))
    assert _verdicts(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_request_values_mirror_response_values() -> None:
    base = _schema({"/v1/things": {"post": _operation(request=_object({"kind": {"enum": ["a"]}}))}})
    head = _schema(
        {"/v1/things": {"post": _operation(request=_object({"kind": {"enum": ["a", "b"]}}))}}
    )
    assert _verdicts(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}
    assert _verdicts(head, base) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_became_nullable_breaks_the_old_app_and_the_reverse_the_new() -> None:
    base = _one(_object({"name": {"type": "string"}}))
    head = _one(_object({"name": {"anyOf": [{"type": "string"}, {"type": "null"}]}}))
    assert _verdicts(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    assert _verdicts(head, base) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_required_changes_follow_the_reader() -> None:
    base = _one(_object({"name": {"type": "string"}}, required=[]))
    head = _one(_object({"name": {"type": "string"}}, required=["name"]))
    assert _verdicts(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}
    assert _verdicts(head, base) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_a_parameter_becoming_an_array_of_the_same_scalar_is_compatible() -> None:
    """The approvals status case."""
    scalar = {"name": "status", "in": "query", "required": False, "schema": {"enum": ["a"]}}
    array = {
        "name": "status",
        "in": "query",
        "required": False,
        "schema": {"type": "array", "items": {"enum": ["a"]}},
    }
    base = _schema({"/v1/things": {"get": _operation(parameters=[scalar])}})
    head = _schema({"/v1/things": {"get": _operation(parameters=[array])}})
    assert _verdicts(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def test_a_new_run_event_member_is_compatible_because_the_baseline_skips_it() -> None:
    def event(name: str) -> dict[str, Any]:
        return _object({"type": {"const": name}, "text": {"type": "string"}})

    base = _one({"oneOf": [event("text")], "discriminator": {"propertyName": "type"}})
    head = _one(
        {"oneOf": [event("text"), event("card")], "discriminator": {"propertyName": "type"}}
    )
    assert _verdicts(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def test_a_new_union_member_outside_run_events_breaks_the_old_app() -> None:
    base = _one({"anyOf": [_object({"a": {"type": "string"}})]})
    head = _one({"anyOf": [_object({"a": {"type": "string"}}), _object({"b": {"type": "string"}})]})
    assert _verdicts(base, head)[OLD_APP] == {"breaking"}


def test_a_type_change_breaks_both_pairs() -> None:
    base = _one(_object({"count": {"type": "integer"}}))
    head = _one(_object({"count": {"type": "string"}}))
    assert _verdicts(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"breaking"}}


def test_an_unrecognised_change_is_unclassified() -> None:
    base = _one(_object({"name": {"type": "string", "pattern": "^a"}}))
    head = _one(_object({"name": {"type": "string", "pattern": "^b"}}))
    assert _verdicts(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_noise_keys_and_set_order_are_not_differences() -> None:
    base = _one(_object({"kind": {"type": "string", "enum": ["a", "b"], "description": "old"}}))
    head = _one(_object({"kind": {"type": "string", "enum": ["b", "a"], "description": "new"}}))
    assert classify(base, head) == []
