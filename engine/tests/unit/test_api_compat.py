"""Unit tests: the contract classifier, per class in both directions
(task 365, PR #333 review). One bump covers both pairs, so each case
pins both verdicts."""

from maxd.json_types import JsonObject, JsonValue
from support.api_compat import NEW_APP, OLD_APP, classify

_NO_OPEN: frozenset[str] = frozenset()


def _schema(paths: JsonObject, components: JsonObject) -> JsonObject:
    return {
        "info": {"title": "Max engine", "version": "0.1.0"},
        "paths": paths,
        "components": {"schemas": components},
    }


def _operation(
    response: JsonObject, request: JsonValue, parameters: list[JsonValue] | None
) -> JsonObject:
    operation: JsonObject = {
        "responses": {
            "200": {
                "description": "ok",
                "content": {"application/json": {"schema": response}},
            }
        }
    }
    if request is not None:
        operation["requestBody"] = {"content": {"application/json": {"schema": request}}}
    if parameters is not None:
        operation["parameters"] = list[JsonValue](parameters)
    return operation


def _get(response: JsonObject) -> JsonObject:
    return _schema({"/v1/things": {"get": _operation(response, None, None)}}, {})


def _post(request: JsonObject) -> JsonObject:
    return _schema({"/v1/things": {"post": _operation({"type": "object"}, request, None)}}, {})


def _params(parameters: list[JsonValue]) -> JsonObject:
    return _schema({"/v1/things": {"get": _operation({"type": "object"}, None, parameters)}}, {})


def _verdicts(
    baseline: JsonObject, head: JsonObject, open_fields: frozenset[str]
) -> dict[str, set[str]]:
    verdicts: dict[str, set[str]] = {OLD_APP: set(), NEW_APP: set()}
    for difference in classify(baseline, head, open_fields):
        verdicts[difference.pair].add(difference.verdict)
    return verdicts


def _both(baseline: JsonObject, head: JsonObject) -> dict[str, set[str]]:
    return _verdicts(baseline, head, _NO_OPEN)


def _object(properties: JsonObject, required: list[str], extra: JsonObject) -> JsonObject:
    return {
        "type": "object",
        "properties": properties,
        "required": list[JsonValue](required),
        **extra,
    }


def _required(properties: JsonObject) -> JsonObject:
    return _object(properties, sorted(properties), {})


def test_a_removed_route_breaks_the_old_app_and_an_added_one_the_new() -> None:
    base = _schema({"/v1/old": {"get": _operation({"type": "object"}, None, None)}}, {})
    head = _schema({"/v1/new": {"get": _operation({"type": "object"}, None, None)}}, {})
    verdicts = _both(base, head)
    assert verdicts[OLD_APP] == {"breaking", "compatible"}
    assert verdicts[NEW_APP] == {"breaking", "compatible"}


def test_a_renamed_component_with_the_same_fields_is_noise() -> None:
    """The ScheduleSpec -> ScheduleCreate case: never compare by name."""
    fields: JsonObject = {"name": {"type": "string"}}
    spec = _object(fields, ["name"], {"additionalProperties": False})
    base = _schema(
        {
            "/v1/things": {
                "post": _operation({"type": "object"}, {"$ref": "#/components/schemas/Spec"}, None)
            }
        },
        {"Spec": spec},
    )
    head = _schema(
        {
            "/v1/things": {
                "post": _operation(
                    {"type": "object"}, {"$ref": "#/components/schemas/Create"}, None
                )
            }
        },
        {"Create": spec},
    )
    assert classify(base, head, _NO_OPEN) == []


def test_a_field_named_title_is_seen() -> None:
    """Item 1 (blocker): title inside properties was invisible;
    removing/retyping it gave 0 differences on 569d2c5f."""
    base = _get(_required({"title": {"type": "string"}, "name": {"type": "string"}}))
    removed = _get(_required({"name": {"type": "string"}}))
    assert _both(base, removed) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    retyped = _get(_required({"title": {"type": "integer"}, "name": {"type": "string"}}))
    assert _both(base, retyped)[OLD_APP] == {"breaking"}
    described = _get(_required({"description": {"type": "string"}}))
    assert _both(described, _get(_required({})))[OLD_APP] == {"breaking"}


def test_response_field_added_required_breaks_only_the_new_app() -> None:
    base = _get(_required({"name": {"type": "string"}}))
    head = _get(_required({"name": {"type": "string"}, "extra": {"type": "string"}}))
    assert _both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_response_field_removed_breaks_only_the_old_app() -> None:
    base = _get(_required({"name": {"type": "string"}, "extra": {"type": "string"}}))
    head = _get(_required({"name": {"type": "string"}}))
    assert _both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_request_field_added_breaks_the_new_app_when_the_old_forbids_unknown() -> None:
    """The schedule proof case."""
    base = _post(_object({"name": {"type": "string"}}, ["name"], {"additionalProperties": False}))
    head = _post(
        _object(
            {"name": {"type": "string"}, "proof": {"type": "string"}},
            ["name"],
            {"additionalProperties": False},
        )
    )
    assert _both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_request_field_added_required_breaks_the_old_app() -> None:
    base = _post(_required({"name": {"type": "string"}}))
    head = _post(_required({"name": {"type": "string"}, "proof": {"type": "string"}}))
    assert _both(base, head)[OLD_APP] == {"breaking"}


def test_a_removed_optional_request_field_breaks_the_old_app() -> None:
    """Item 6: renaming message_id passed on 569d2c5f (compatible),
    losing the old app's idempotency key silently."""
    base = _post(_object({"message_id": {"type": "string"}}, [], {}))
    head = _post(_object({"client_id": {"type": "string"}}, [], {}))
    verdicts = _both(base, head)
    assert verdicts[OLD_APP] == {"breaking", "compatible"}  # removed breaks, added is fine
    details = [d.detail for d in classify(base, head, _NO_OPEN) if d.pair == OLD_APP]
    assert any("message_id: field removed" in detail for detail in details)


def test_a_new_response_value_breaks_the_old_app_unless_it_reads_openly() -> None:
    """The read_memory case, and the open-fields list that excuses it."""
    base = _get(_required({"kind": {"type": "string", "enum": ["a"]}}))
    head = _get(_required({"kind": {"type": "string", "enum": ["a", "b"]}}))
    assert _both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    open_fields = frozenset({"GET /v1/things response 200.kind"})
    assert _verdicts(base, head, open_fields) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"compatible"},
    }


def test_a_removed_response_value_breaks_the_new_app() -> None:
    base = _get(_required({"kind": {"type": "string", "enum": ["a", "b"]}}))
    head = _get(_required({"kind": {"type": "string", "enum": ["a"]}}))
    assert _both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_request_values_mirror_response_values() -> None:
    base = _post(_required({"kind": {"enum": ["a"]}}))
    head = _post(_required({"kind": {"enum": ["a", "b"]}}))
    assert _both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}
    assert _both(head, base) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_became_nullable_breaks_the_old_app_and_the_reverse_the_new() -> None:
    base = _get(_required({"name": {"type": "string"}}))
    head = _get(_required({"name": {"anyOf": [{"type": "string"}, {"type": "null"}]}}))
    assert _both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    assert _both(head, base) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_required_changes_follow_the_reader() -> None:
    base = _get(_object({"name": {"type": "string"}}, [], {}))
    head = _get(_object({"name": {"type": "string"}}, ["name"], {}))
    assert _both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}
    assert _both(head, base) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_a_request_field_becoming_required_breaks_the_old_app() -> None:
    """Item 10 mutation guard: only responses were covered."""
    base = _post(_object({"name": {"type": "string"}}, [], {}))
    head = _post(_object({"name": {"type": "string"}}, ["name"], {}))
    assert _both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    assert _both(head, base) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def _param(name: str, required: bool, schema: JsonObject) -> JsonObject:
    return {"name": name, "in": "query", "required": required, "schema": schema}


def test_a_parameter_becoming_an_array_of_the_same_scalar_is_compatible() -> None:
    """The approvals status case."""
    scalar = _param("status", False, {"enum": ["a"]})
    array = _param("status", False, {"type": "array", "items": {"enum": ["a"]}})
    assert _both(_params([scalar]), _params([array])) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"compatible"},
    }


def test_a_parameter_array_back_to_scalar_breaks() -> None:
    """Item 3: array -> scalar was compatible on 569d2c5f."""
    scalar = _param("status", False, {"enum": ["a"]})
    array = _param("status", False, {"type": "array", "items": {"enum": ["a"]}})
    assert _both(_params([array]), _params([scalar]))[OLD_APP] != {"compatible"}


def test_a_parameter_becoming_required_breaks_the_old_app() -> None:
    """Item 3: required:true showed only as a default change."""
    optional = _param("include_started", False, {"type": "boolean", "default": False})
    required = _param("include_started", True, {"type": "boolean", "default": False})
    assert _both(_params([optional]), _params([required])) == {
        OLD_APP: {"breaking"},
        NEW_APP: {"compatible"},
    }


def test_a_removed_parameter_breaks_the_old_app() -> None:
    """Item 3: a removed parameter was compatible on 569d2c5f."""
    param = _param("status", False, {"type": "string"})
    assert _both(_params([param]), _params([])) == {
        OLD_APP: {"breaking"},
        NEW_APP: {"compatible"},
    }


def test_a_parameter_schema_change_is_classified() -> None:
    """Item 10 mutation guard: parameter schema changes."""
    base = _params([_param("count", False, {"type": "integer"})])
    head = _params([_param("count", False, {"type": "string"})])
    assert _both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"breaking"}}


def _event(name: str) -> JsonObject:
    return _required({"type": {"const": name}, "text": {"type": "string"}})


def _union_schema(path: str, method: str, members: list[JsonValue]) -> JsonObject:
    union: JsonObject = {"oneOf": members, "discriminator": {"propertyName": "type"}}
    if method == "get":
        operation = _operation(union, None, None)
    else:
        operation = _operation({"type": "object"}, union, None)
    return _schema({path: {method: operation}}, {})


def test_a_new_run_event_member_is_compatible_because_the_baseline_skips_it() -> None:
    base = _union_schema("/v1/runs/{run_id}/events", "get", [_event("text")])
    head = _union_schema("/v1/runs/{run_id}/events", "get", [_event("text"), _event("card")])
    assert _both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def test_a_new_member_of_any_other_type_union_breaks_the_old_app() -> None:
    """Item 2: the exemption fired for any type union, requests
    included; compatible on 569d2c5f."""
    base = _union_schema("/v1/messages", "get", [_event("text")])
    head = _union_schema("/v1/messages", "get", [_event("text"), _event("chart")])
    assert _both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    base_req = _union_schema("/v1/runs/{run_id}/events", "post", [_event("text")])
    head_req = _union_schema("/v1/runs/{run_id}/events", "post", [_event("text"), _event("card")])
    assert _both(base_req, head_req) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_a_new_union_member_outside_run_events_breaks_the_old_app() -> None:
    base = _get({"anyOf": [_required({"a": {"type": "string"}})]})
    head = _get(
        {"anyOf": [_required({"a": {"type": "string"}}), _required({"b": {"type": "string"}})]}
    )
    assert _both(base, head)[OLD_APP] == {"breaking"}


def test_union_members_do_not_collide_on_a_truncated_key() -> None:
    """Item 7: truncated member keys collided on 569d2c5f."""
    long_name = "a" * 60
    first = _required({long_name: {"type": "string"}, "x": {"type": "string"}})
    second = _required({long_name: {"type": "string"}, "y": {"type": "string"}})
    base = _get({"anyOf": [first, second]})
    head = _get({"anyOf": [first]})
    assert _both(base, head)[NEW_APP] == {"breaking"}


def test_a_key_beside_any_of_is_compared() -> None:
    """Item 8: a pattern beside anyOf gave 0 differences."""
    base = _post(_required({"message_id": {"anyOf": [{"type": "string"}, {"type": "null"}]}}))
    head = _post(
        _required(
            {"message_id": {"anyOf": [{"type": "string"}, {"type": "null"}], "pattern": "^x"}}
        )
    )
    assert _both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_a_dict_fields_value_schema_is_compared() -> None:
    """Item 4: dict values string -> integer gave 0 differences."""
    base = _get(
        _required({"sources": {"type": "object", "additionalProperties": {"type": "string"}}})
    )
    head = _get(
        _required({"sources": {"type": "object", "additionalProperties": {"type": "integer"}}})
    )
    assert _both(base, head)[OLD_APP] == {"breaking"}
    bool_side = _get(_required({"sources": {"type": "object", "additionalProperties": True}}))
    assert _both(base, bool_side) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_media_types_are_compared() -> None:
    """Item 5: media-type changes were invisible on 569d2c5f."""
    base = _get({"type": "object"})
    head = _schema(
        {
            "/v1/things": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {"text/plain": {"schema": {"type": "object"}}},
                        }
                    }
                }
            }
        },
        {},
    )
    assert _both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}
    moved = _schema(
        {
            "/v1/things": {
                "post": {
                    "requestBody": {
                        "content": {"multipart/form-data": {"schema": {"type": "object"}}}
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
        {},
    )
    assert _both(_post({"type": "object"}), moved)[OLD_APP] == {"unclassified", "compatible"}


def test_a_changed_request_default_breaks_the_old_app() -> None:
    """Item 9: request default change was compatible on 569d2c5f;
    the stable-20261211 timezone row now reports breaking."""
    base = _post(_object({"timezone": {"type": "string", "default": "UTC"}}, [], {}))
    head = _post(_object({"timezone": {"type": "string", "default": "Europe/Helsinki"}}, [], {}))
    assert _both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    base_resp = _get(_object({"timezone": {"type": "string", "default": "UTC"}}, [], {}))
    head_resp = _get(
        _object({"timezone": {"type": "string", "default": "Europe/Helsinki"}}, [], {})
    )
    assert _both(base_resp, head_resp) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def test_array_items_on_one_side_only_is_unclassified() -> None:
    """Item 10 mutation guard."""
    base = _get(_required({"tags": {"type": "array", "items": {"type": "string"}}}))
    head = _get(_required({"tags": {"type": "array"}}))
    assert _both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_a_type_change_breaks_both_pairs() -> None:
    base = _get(_required({"count": {"type": "integer"}}))
    head = _get(_required({"count": {"type": "string"}}))
    assert _both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"breaking"}}


def test_an_unrecognised_change_is_unclassified() -> None:
    base = _get(_required({"name": {"type": "string", "pattern": "^a"}}))
    head = _get(_required({"name": {"type": "string", "pattern": "^b"}}))
    assert _both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_noise_keys_and_set_order_are_not_differences() -> None:
    base = _get(_required({"kind": {"type": "string", "enum": ["a", "b"], "description": "old"}}))
    head = _get(_required({"kind": {"type": "string", "enum": ["b", "a"], "description": "new"}}))
    assert classify(base, head, _NO_OPEN) == []
