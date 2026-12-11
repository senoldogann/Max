"""Generated OpenAPI has named schemas for every response model.

The schema feeds Swift model generation; a route returning a plain dict
would only produce an anonymous inline schema, so this test pins the names
the client code depends on, including the discriminated run event union.
"""

from pathlib import Path
from typing import cast

from maxd.api import create_app
from maxd.json_types import JsonObject, JsonValue
from maxd.settings import Settings

EXPECTED_SCHEMAS = (
    "ConversationOut",
    "MessageOut",
    "CreatedRun",
    "ActiveRunOut",
    "StoppedRunsOut",
    "VersionOut",
    "HealthOut",
    "TextDeltaEvent",
    "ToolCallEvent",
    "UsageEvent",
    "DoneEvent",
    "StartedEvent",
    "ErrorEvent",
    "ApprovalRequestedEvent",
    "ApprovalResolvedEvent",
    "ActivityItemOut",
)

EXPECTED_EVENT_REFS = {
    "TextDeltaEvent",
    "ToolCallEvent",
    "UsageEvent",
    "DoneEvent",
    "StartedEvent",
    "ErrorEvent",
    "ApprovalRequestedEvent",
    "ApprovalResolvedEvent",
}


def _as_object(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict)
    return value


def _as_list(value: JsonValue) -> list[JsonValue]:
    assert isinstance(value, list)
    return value


def _as_string(value: JsonValue) -> str:
    assert isinstance(value, str)
    return value


def _child(value: JsonValue, key: str) -> JsonValue:
    return _as_object(value)[key]


def _openapi(tmp_path: Path) -> JsonObject:
    app = create_app(Settings(data_dir=tmp_path), None)
    return cast(JsonObject, app.openapi())


def _response_schema(schema: JsonObject, path: str, method: str, status: str) -> JsonObject:
    operation = _as_object(_child(_child(schema["paths"], path), method))
    responses = _as_object(operation["responses"])
    content = _as_object(_child(_as_object(responses[status]), "content"))
    media = _as_object(content["application/json"])
    return _as_object(media["schema"])


def test_openapi_has_named_response_schemas(tmp_path: Path) -> None:
    schema = _openapi(tmp_path)
    schemas = _as_object(_child(schema["components"], "schemas"))
    for name in EXPECTED_SCHEMAS:
        assert name in schemas, f"missing named schema: {name}"
    for name in EXPECTED_EVENT_REFS:
        required = _as_list(_child(schemas[name], "required"))
        assert "type" in required, f"{name} must require its discriminator"
    tool_call = _as_object(schemas["ToolCallEvent"])
    properties = _as_object(tool_call["properties"])
    assert "id" in properties
    assert "name" in properties


def test_openapi_says_the_server_fills_in_a_schedule_zone(tmp_path: Path) -> None:
    schemas = _as_object(_child(_openapi(tmp_path)["components"], "schemas"))
    # The create body is ScheduleCreate since task 215 (it carries the
    # proof beside the spec); it inherits the timezone field.
    zone = _as_object(_child(_child(schemas["ScheduleCreate"], "properties"), "timezone"))
    assert "default" not in zone
    assert "the server fills in the Mac's zone" in _as_string(zone["description"])


def test_openapi_sse_route_references_event_union(tmp_path: Path) -> None:
    schema = _openapi(tmp_path)
    operation = _as_object(_child(_child(schema["paths"], "/v1/runs/{run_id}/events"), "get"))
    responses = _as_object(operation["responses"])
    content = _as_object(_child(_as_object(responses["200"]), "content"))
    sse = _as_object(content["text/event-stream"])
    event_schema = _as_object(sse["schema"])
    refs = {
        _as_string(_child(item, "$ref")).removeprefix("#/components/schemas/")
        for item in _as_list(event_schema["oneOf"])
    }
    assert refs == EXPECTED_EVENT_REFS
    discriminator = _as_object(event_schema["discriminator"])
    assert discriminator["propertyName"] == "type"


def test_openapi_routes_reference_named_schemas(tmp_path: Path) -> None:
    schema = _openapi(tmp_path)
    assert _response_schema(schema, "/v1/conversations", "post", "201") == {
        "$ref": "#/components/schemas/ConversationOut"
    }
    assert _response_schema(schema, "/v1/conversations", "get", "200")["items"] == {
        "$ref": "#/components/schemas/ConversationOut"
    }
    assert _response_schema(schema, "/v1/conversations/{conversation_id}", "patch", "200") == {
        "$ref": "#/components/schemas/ConversationOut"
    }
    assert _response_schema(schema, "/v1/conversations/{conversation_id}", "get", "200") == {
        "$ref": "#/components/schemas/ConversationOut"
    }
    # Deleting a chat answers 204 with no body, so there is no schema to name.
    delete = _as_object(
        _child(_child(schema["paths"], "/v1/conversations/{conversation_id}"), "delete")
    )
    assert _as_object(delete["responses"])["204"] == {"description": "Successful Response"}
    assert _response_schema(schema, "/v1/health", "get", "200") == {
        "$ref": "#/components/schemas/HealthOut"
    }
    assert _response_schema(schema, "/v1/version", "get", "200") == {
        "$ref": "#/components/schemas/VersionOut"
    }


def test_goal_and_schedule_response_models(tmp_path: Path) -> None:
    schema = _openapi(tmp_path)
    assert _response_schema(schema, "/v1/goals", "post", "201") == {
        "$ref": "#/components/schemas/GoalOut"
    }
    assert _response_schema(schema, "/v1/schedules/{schedule_id}", "patch", "200") == {
        "$ref": "#/components/schemas/ScheduleOut"
    }
