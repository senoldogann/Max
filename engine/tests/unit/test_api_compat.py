"""Unit tests: the contract classifier, per class in both directions
(task 365, PR #333 review). One bump covers both pairs, so each case
pins both verdicts. Round-2 cases live in test_api_compat_round2.py;
the toy schema builders in support.api_compat_toys."""

from maxd.json_types import JsonObject, JsonValue
from support.api_compat import NEW_APP, OLD_APP, classify
from support.api_compat_toys import (
    NO_OPEN,
    both,
    event,
    get,
    object_schema,
    operation,
    param,
    params,
    post,
    required,
    schema,
    union_schema,
    verdicts,
)


def test_a_removed_route_breaks_the_old_app_and_an_unlisted_added_one_the_new_app() -> None:
    """A removed route is still breaking for an old app with a new engine.
    An added one is compatible for the old app, which does not know it,
    and breaking for the new app with the old engine unless
    guarded-routes.json names its capability (task 526; the planted tests
    are in tests/integration/test_api_compat_guarded_routes.py)."""
    base = schema({"/v1/old": {"get": operation({"type": "object"}, None, None)}}, {})
    head = schema({"/v1/new": {"get": operation({"type": "object"}, None, None)}}, {})
    verdicts = both(base, head)
    assert verdicts[OLD_APP] == {"breaking", "compatible"}
    assert verdicts[NEW_APP] == {"compatible", "breaking"}


def test_a_renamed_component_with_the_same_fields_is_noise() -> None:
    """The ScheduleSpec -> ScheduleCreate case: never compare by name."""
    fields: JsonObject = {"name": {"type": "string"}}
    spec = object_schema(fields, ["name"], {"additionalProperties": False})
    base = schema(
        {
            "/v1/things": {
                "post": operation({"type": "object"}, {"$ref": "#/components/schemas/Spec"}, None)
            }
        },
        {"Spec": spec},
    )
    head = schema(
        {
            "/v1/things": {
                "post": operation({"type": "object"}, {"$ref": "#/components/schemas/Create"}, None)
            }
        },
        {"Create": spec},
    )
    assert classify(base, head, NO_OPEN) == []


def test_a_field_named_title_is_seen() -> None:
    """Item 1 (blocker): title inside properties was invisible;
    removing/retyping it gave 0 differences on 569d2c5f."""
    base = get(required({"title": {"type": "string"}, "name": {"type": "string"}}))
    removed = get(required({"name": {"type": "string"}}))
    assert both(base, removed) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    retyped = get(required({"title": {"type": "integer"}, "name": {"type": "string"}}))
    assert both(base, retyped)[OLD_APP] == {"breaking"}
    described = get(required({"description": {"type": "string"}}))
    assert both(described, get(required({})))[OLD_APP] == {"breaking"}


def test_response_field_added_required_breaks_only_the_new_app() -> None:
    base = get(required({"name": {"type": "string"}}))
    head = get(required({"name": {"type": "string"}, "extra": {"type": "string"}}))
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_response_field_removed_breaks_only_the_old_app() -> None:
    base = get(required({"name": {"type": "string"}, "extra": {"type": "string"}}))
    head = get(required({"name": {"type": "string"}}))
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_request_field_added_breaks_the_new_app_when_the_old_forbids_unknown() -> None:
    """The schedule proof case."""
    base = post(
        object_schema({"name": {"type": "string"}}, ["name"], {"additionalProperties": False})
    )
    head = post(
        object_schema(
            {"name": {"type": "string"}, "proof": {"type": "string"}},
            ["name"],
            {"additionalProperties": False},
        )
    )
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_request_field_added_required_breaks_the_old_app() -> None:
    base = post(required({"name": {"type": "string"}}))
    head = post(required({"name": {"type": "string"}, "proof": {"type": "string"}}))
    assert both(base, head)[OLD_APP] == {"breaking"}


def test_a_removed_optional_request_field_breaks_the_old_app() -> None:
    """Item 6: renaming message_id passed on 569d2c5f (compatible),
    losing the old app's idempotency key silently."""
    base = post(object_schema({"message_id": {"type": "string"}}, [], {}))
    head = post(object_schema({"client_id": {"type": "string"}}, [], {}))
    verdicts = both(base, head)
    assert verdicts[OLD_APP] == {"breaking", "compatible"}  # removed breaks, added is fine
    details = [d.detail for d in classify(base, head, NO_OPEN) if d.pair == OLD_APP]
    assert any("message_id: field removed" in detail for detail in details)


def test_a_new_response_value_breaks_the_old_app_unless_it_reads_openly() -> None:
    """The read_memory case, and the open-fields list that excuses it."""
    base = get(required({"kind": {"type": "string", "enum": ["a"]}}))
    head = get(required({"kind": {"type": "string", "enum": ["a", "b"]}}))
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    open_fields = frozenset({"GET /v1/things response 200.kind"})
    assert verdicts(base, head, open_fields) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"compatible"},
    }


def test_a_removed_response_value_breaks_the_new_app() -> None:
    base = get(required({"kind": {"type": "string", "enum": ["a", "b"]}}))
    head = get(required({"kind": {"type": "string", "enum": ["a"]}}))
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_a_new_request_value_is_compatible_and_a_removed_one_breaks_the_old_app() -> None:
    """A value added to a request enum breaks neither pair: an older
    app only sends values that already existed. Removing one breaks
    the old app, which still sends it. Found by the contract gate
    flagging a new path-parameter value as breaking."""
    base = post(required({"kind": {"enum": ["a"]}}))
    head = post(required({"kind": {"enum": ["a", "b"]}}))
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}
    assert both(head, base) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}

    def path_param(values: list[str]) -> JsonObject:
        return params(
            [
                {
                    "name": "name",
                    "in": "path",
                    "required": True,
                    "schema": {"enum": list[JsonValue](values)},
                }
            ]
        )

    assert both(path_param(["a"]), path_param(["a", "b"])) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"compatible"},
    }
    assert both(path_param(["a", "b"]), path_param(["a"])) == {
        OLD_APP: {"breaking"},
        NEW_APP: {"compatible"},
    }


def test_became_nullable_breaks_the_old_app_and_the_reverse_the_new() -> None:
    base = get(required({"name": {"type": "string"}}))
    head = get(required({"name": {"anyOf": [{"type": "string"}, {"type": "null"}]}}))
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    assert both(head, base) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_required_changes_follow_the_reader() -> None:
    base = get(object_schema({"name": {"type": "string"}}, [], {}))
    head = get(object_schema({"name": {"type": "string"}}, ["name"], {}))
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}
    assert both(head, base) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_a_request_field_becoming_required_breaks_the_old_app() -> None:
    """Item 10 mutation guard: only responses were covered."""
    base = post(object_schema({"name": {"type": "string"}}, [], {}))
    head = post(object_schema({"name": {"type": "string"}}, ["name"], {}))
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    assert both(head, base) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_a_parameter_becoming_an_array_of_the_same_scalar_is_compatible() -> None:
    """The approvals status case."""
    scalar = param("status", False, {"enum": ["a"]})
    array = param("status", False, {"type": "array", "items": {"enum": ["a"]}})
    assert both(params([scalar]), params([array])) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"compatible"},
    }


def test_a_parameter_array_back_to_scalar_breaks() -> None:
    """Item 3: array -> scalar was compatible on 569d2c5f."""
    scalar = param("status", False, {"enum": ["a"]})
    array = param("status", False, {"type": "array", "items": {"enum": ["a"]}})
    assert both(params([array]), params([scalar]))[OLD_APP] != {"compatible"}


def test_a_parameter_becoming_required_breaks_the_old_app() -> None:
    """Item 3: required:true showed only as a default change."""
    optional = param("include_started", False, {"type": "boolean", "default": False})
    required = param("include_started", True, {"type": "boolean", "default": False})
    assert both(params([optional]), params([required])) == {
        OLD_APP: {"breaking"},
        NEW_APP: {"compatible"},
    }


def test_a_removed_parameter_breaks_the_old_app() -> None:
    """Item 3: a removed parameter was compatible on 569d2c5f."""
    status = param("status", False, {"type": "string"})
    assert both(params([status]), params([])) == {
        OLD_APP: {"breaking"},
        NEW_APP: {"compatible"},
    }


def test_a_parameter_schema_change_is_classified() -> None:
    """Item 10 mutation guard: parameter schema changes."""
    base = params([param("count", False, {"type": "integer"})])
    head = params([param("count", False, {"type": "string"})])
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"breaking"}}


def test_a_new_run_event_member_is_compatible_because_the_baseline_skips_it() -> None:
    base = union_schema("/v1/runs/{run_id}/events", "get", [event("text")])
    head = union_schema("/v1/runs/{run_id}/events", "get", [event("text"), event("card")])
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def _messages_with_items(members: list[JsonValue]) -> JsonObject:
    """The messages route: an array of messages, each with an array of typed items."""
    items: JsonObject = {
        "oneOf": members,
        "discriminator": {"propertyName": "type", "mapping": {}},
    }
    message = required({"id": {"type": "string"}, "items": {"type": "array", "items": items}})
    response: JsonObject = {"type": "array", "items": message}
    path = "/v1/conversations/{conversation_id}/messages"
    return schema({path: {"get": operation(response, None, None)}}, {})


def test_a_new_message_item_type_is_compatible_because_the_baseline_skips_it() -> None:
    base = _messages_with_items([event("cards")])
    head = _messages_with_items([event("cards"), event("question")])
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def test_a_new_member_of_any_other_type_union_breaks_the_old_app() -> None:
    """Item 2: the exemption fired for any type union, requests
    included; compatible on 569d2c5f."""
    base = union_schema("/v1/messages", "get", [event("text")])
    head = union_schema("/v1/messages", "get", [event("text"), event("chart")])
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    base_req = union_schema("/v1/runs/{run_id}/events", "post", [event("text")])
    head_req = union_schema("/v1/runs/{run_id}/events", "post", [event("text"), event("card")])
    assert both(base_req, head_req) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_a_new_union_member_outside_run_events_breaks_the_old_app() -> None:
    base = get({"anyOf": [required({"a": {"type": "string"}})]})
    head = get(
        {"anyOf": [required({"a": {"type": "string"}}), required({"b": {"type": "string"}})]}
    )
    assert both(base, head)[OLD_APP] == {"breaking"}


def test_union_members_do_not_collide_on_a_truncated_key() -> None:
    """Item 7: truncated member keys collided on 569d2c5f."""
    long_name = "a" * 60
    first = required({long_name: {"type": "string"}, "x": {"type": "string"}})
    second = required({long_name: {"type": "string"}, "y": {"type": "string"}})
    base = get({"anyOf": [first, second]})
    head = get({"anyOf": [first]})
    assert both(base, head)[NEW_APP] == {"breaking"}


def test_a_key_beside_any_of_is_compared() -> None:
    """Item 8: a pattern beside anyOf gave 0 differences."""
    base = post(required({"message_id": {"anyOf": [{"type": "string"}, {"type": "null"}]}}))
    head = post(
        required({"message_id": {"anyOf": [{"type": "string"}, {"type": "null"}], "pattern": "^x"}})
    )
    assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_a_dict_fields_value_schema_is_compared() -> None:
    """Item 4: dict values string -> integer gave 0 differences."""
    base = get(
        required({"sources": {"type": "object", "additionalProperties": {"type": "string"}}})
    )
    head = get(
        required({"sources": {"type": "object", "additionalProperties": {"type": "integer"}}})
    )
    assert both(base, head)[OLD_APP] == {"breaking"}
    bool_side = get(required({"sources": {"type": "object", "additionalProperties": True}}))
    assert both(base, bool_side) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_media_types_are_compared() -> None:
    """Item 5: media-type changes were invisible on 569d2c5f."""
    base = get({"type": "object"})
    head = schema(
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
    assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}
    moved = schema(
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
    assert both(post({"type": "object"}), moved)[OLD_APP] == {"unclassified", "compatible"}


def test_a_changed_request_default_breaks_the_old_app() -> None:
    """Item 9: request default change was compatible on 569d2c5f;
    the stable-20261211 timezone row now reports breaking."""
    base = post(object_schema({"timezone": {"type": "string", "default": "UTC"}}, [], {}))
    head = post(
        object_schema({"timezone": {"type": "string", "default": "Europe/Helsinki"}}, [], {})
    )
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}
    base_resp = get(object_schema({"timezone": {"type": "string", "default": "UTC"}}, [], {}))
    head_resp = get(
        object_schema({"timezone": {"type": "string", "default": "Europe/Helsinki"}}, [], {})
    )
    assert both(base_resp, head_resp) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def test_array_items_on_one_side_only_is_unclassified() -> None:
    """Item 10 mutation guard."""
    base = get(required({"tags": {"type": "array", "items": {"type": "string"}}}))
    head = get(required({"tags": {"type": "array"}}))
    assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_a_type_change_breaks_both_pairs() -> None:
    base = get(required({"count": {"type": "integer"}}))
    head = get(required({"count": {"type": "string"}}))
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"breaking"}}


def test_an_unrecognised_change_is_unclassified() -> None:
    base = get(required({"name": {"type": "string", "pattern": "^a"}}))
    head = get(required({"name": {"type": "string", "pattern": "^b"}}))
    assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_noise_keys_and_set_order_are_not_differences() -> None:
    base = get(required({"kind": {"type": "string", "enum": ["a", "b"], "description": "old"}}))
    head = get(required({"kind": {"type": "string", "enum": ["b", "a"], "description": "new"}}))
    assert classify(base, head, NO_OPEN) == []


def _message_post(text_bound: int) -> JsonObject:
    """The messages POST, whose ``text`` bound the attachments feature widens."""
    body = required({"text": {"type": "string", "minLength": text_bound}})
    path = "/v1/conversations/{conversation_id}/messages"
    return schema({path: {"post": operation({"type": "object"}, body, None)}}, {})


def test_a_widened_request_bound_behind_a_feature_is_compatible() -> None:
    """``text`` may become empty beside ``attachment_ids``: the older app never
    sends the wider shape, and the newer app sends it only after the version
    answer listed the feature (docs/composer-attachments.md)."""
    assert both(_message_post(1), _message_post(0)) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"compatible"},
    }
    narrowed = both(_message_post(0), _message_post(1))
    assert narrowed == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_a_widened_request_bound_on_any_other_route_breaks_the_new_app() -> None:
    """Review M4: an old engine answers the wider value with 422, so the
    exemption holds only for the guarded field."""
    base = post(required({"text": {"type": "string", "minLength": 1, "maxLength": 10}}))
    head = post(required({"text": {"type": "string", "minLength": 0, "maxLength": 20}}))
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}
    narrowed = both(head, base)
    assert narrowed == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def _decision_post(extra: str | None) -> JsonObject:
    """The approval decision POST, whose body forbids unknown fields."""
    fields: JsonObject = {"allow": {"type": "boolean"}}
    if extra is not None:
        fields[extra] = {"type": "boolean"}
    body = object_schema(fields, ["allow"], {"additionalProperties": False})
    path = "/v1/approvals/{approval_id}/decision"
    return schema({path: {"post": operation({"type": "object"}, body, None)}}, {})


def test_a_guarded_request_field_added_is_compatible() -> None:
    """``always_allow_site`` (task 246): the older app never sends it, and
    the newer app encodes it only when true and after the version answer
    listed the ``always_allow_site`` feature, so an old engine whose
    decision body forbids unknown fields never receives it."""
    assert both(_decision_post(None), _decision_post("always_allow_site")) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"compatible"},
    }


def test_an_unguarded_request_field_added_on_a_forbidding_model_breaks() -> None:
    """Planted beside the guarded field (task 246): the exemption names
    one field, so any other added field on the same forbidding body
    still breaks the new app against the old engine."""
    assert both(_decision_post(None), _decision_post("always_allow_everything")) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"breaking"},
    }


def test_a_widened_response_bound_is_not_excused() -> None:
    base = get(required({"name": {"type": "string", "maxLength": 10}}))
    head = get(required({"name": {"type": "string", "maxLength": 20}}))
    assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_a_request_that_refuses_unknown_fields_is_compatible() -> None:
    """``extra="forbid"`` on a body: the older app sends only fields it knows."""
    base = post(object_schema({"text": {"type": "string"}}, ["text"], {}))
    head = post(
        object_schema({"text": {"type": "string"}}, ["text"], {"additionalProperties": False})
    )
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def test_a_free_form_map_that_starts_refusing_keys_is_not_excused() -> None:
    base = post(required({"fields": {"type": "object"}}))
    head = post(required({"fields": {"type": "object", "additionalProperties": False}}))
    assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}
