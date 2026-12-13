"""Unit tests: contract classifier, PR #333 re-check round 2
(task 365). Findings 1 and 5, and one test per surviving mutation
M6-M11 and M13, so each rule is pinned by a test that fails when
the rule is deleted."""

from maxd.json_types import JsonObject
from support.api_compat import NEW_APP, OLD_APP, classify
from support.api_compat_toys import (
    NO_OPEN,
    both,
    event,
    get,
    operation,
    param,
    params,
    post,
    required,
    schema,
    union_schema,
)


def test_a_renamed_discriminated_component_is_noise() -> None:
    """Round-2 finding 1: renaming DoneEvent -> DoneEvt with the same
    fields changed only discriminator.mapping, and reported
    unclassified on a99816c6."""
    done = event("done")
    started = event("started")

    def document(name: str) -> JsonObject:
        union: JsonObject = {
            "oneOf": [{"$ref": f"#/components/schemas/{name}"}, started],
            "discriminator": {
                "propertyName": "type",
                "mapping": {
                    "done": f"#/components/schemas/{name}",
                    "started": "#/components/schemas/StartedEvent",
                },
            },
        }
        return schema(
            {"/v1/runs/{run_id}/events": {"get": operation(union, None, None)}},
            {name: done},
        )

    assert classify(document("DoneEvent"), document("DoneEvt"), NO_OPEN) == []


def test_a_changed_discriminator_property_name_is_unclassified() -> None:
    """Only the mapping is noise; propertyName still counts."""
    base = union_schema("/v1/messages", "get", [event("text"), event("chart")])
    head = union_schema("/v1/messages", "get", [event("text"), event("chart")])
    paths = head["paths"]
    assert isinstance(paths, dict)
    messages = paths["/v1/messages"]
    assert isinstance(messages, dict)
    get_op = messages["get"]
    assert isinstance(get_op, dict)
    responses = get_op["responses"]
    assert isinstance(responses, dict)
    ok = responses["200"]
    assert isinstance(ok, dict)
    content = ok["content"]
    assert isinstance(content, dict)
    json_media = content["application/json"]
    assert isinstance(json_media, dict)
    union = json_media["schema"]
    assert isinstance(union, dict)
    union["discriminator"] = {"propertyName": "kind", "mapping": {}}
    assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_a_shared_union_members_field_removed_breaks_the_old_app() -> None:
    """Round-2 mutation M7: members present on both sides were never
    pinned field by field; ErrorEvent.message removed gave 0
    differences with the shared-member loop deleted."""
    error = required({"type": {"const": "error"}, "message": {"type": "string"}})
    shrunk = required({"type": {"const": "error"}})
    base = union_schema("/v1/runs/{run_id}/events", "get", [error, event("done")])
    head = union_schema("/v1/runs/{run_id}/events", "get", [shrunk, event("done")])
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_a_removed_request_union_member_breaks_the_old_app() -> None:
    """Round-2 mutation M6."""
    base = union_schema("/v1/things", "post", [event("text"), event("card")])
    head = union_schema("/v1/things", "post", [event("text")])
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_an_added_response_status_breaks_the_new_app() -> None:
    """Round-2 mutation M8."""
    base = get({"type": "object"})
    head = schema(
        {
            "/v1/things": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        },
                        "201": {"description": "created"},
                    }
                }
            }
        },
        {},
    )
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_a_response_body_appearing_or_vanishing_is_unclassified() -> None:
    """Round-2 mutation M9."""
    bare = schema({"/v1/things": {"get": {"responses": {"200": {"description": "ok"}}}}}, {})
    bodied = get({"type": "object"})
    assert both(bare, bodied) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}
    assert both(bodied, bare) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_an_added_request_body_breaks_the_old_app() -> None:
    """Round-2 mutation M10."""
    base = schema({"/v1/things": {"post": operation({"type": "object"}, None, None)}}, {})
    head = post(required({"name": {"type": "string"}}))
    assert both(base, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_a_format_change_is_unclassified() -> None:
    """Round-2 mutation M11."""
    base = get(required({"when": {"type": "string", "format": "date-time"}}))
    head = get(required({"when": {"type": "string", "format": "uuid"}}))
    assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_an_added_required_parameter_breaks_the_old_app() -> None:
    """Round-2 mutation M13; an optional one is compatible."""
    required = param("cursor", True, {"type": "string"})
    optional = param("cursor", False, {"type": "string"})
    assert both(params([]), params([required])) == {
        OLD_APP: {"breaking"},
        NEW_APP: {"compatible"},
    }
    assert both(params([]), params([optional])) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"compatible"},
    }


def test_a_known_key_beside_a_union_is_compared() -> None:
    """Round-2 finding 5: type/enum/items beside anyOf were silent."""
    base = post(required({"message_id": {"anyOf": [{"type": "string"}, {"type": "null"}]}}))
    # items/required/properties/additionalProperties: round-3
    # finding 3, mutations N3 and N4 survived without them.
    extras: list[JsonObject] = [
        {"type": "integer"},
        {"enum": ["a"]},
        {"oneOf": [{"type": "string"}]},
        {"items": {"type": "string"}},
        {"required": ["message_id"]},
        {"properties": {"other": {"type": "string"}}},
        {"additionalProperties": False},
    ]
    for extra in extras:
        message_id: JsonObject = {"anyOf": [{"type": "string"}, {"type": "null"}], **extra}
        head = post(required({"message_id": message_id}))
        assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}, extra
