"""Generated OpenAPI has named schemas for every response model.

The schema feeds Swift model generation; a route returning a plain dict
would only produce an anonymous inline schema, so this test pins the names
the client code depends on, including the discriminated run event union.
"""

import json
import subprocess
from pathlib import Path
from typing import cast

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.json_types import JsonObject, JsonValue
from maxd.response_model import SENT_REQUIRED_KEY, SENT_REQUIRED_VALUE
from maxd.settings import Settings

EXPECTED_SCHEMAS = (
    "ConversationOut",
    "ConversationChangeOut",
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
    "PrivacySummaryOut",
    "EraseOut",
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
    "VaultFillEvent",
    "ToolStepEventOut",
    "StepRefusedEvent",
    "SecretRequestedEvent",
    "SecretResolvedEvent",
    "HelpRequestedEvent",
    "HelpResolvedEvent",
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
    schema = cast(JsonObject, app.openapi())
    # scripts/generate_openapi.py stamps the API version into info;
    # mirror it so the committed file compares equal (task 365).
    cast(JsonObject, schema["info"])["x-max-api-version"] = API_VERSION
    cast(JsonObject, schema["info"])[SENT_REQUIRED_KEY] = SENT_REQUIRED_VALUE
    return schema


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
    # Revising a turn starts a run like any accepted message.
    for route in ("edit", "regenerate"):
        path = f"/v1/conversations/{{conversation_id}}/messages/{{message_id}}/{route}"
        assert _response_schema(schema, path, "post", "201") == {
            "$ref": "#/components/schemas/CreatedRun"
        }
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


def _breaking_changes(committed: JsonObject, generated: JsonObject) -> list[str]:
    """Removals a client built against ``committed`` would break on.

    Removed paths and operations, removed component schemas and fields, and
    removed enum values. Additions are not breaking.
    """
    breaking: list[str] = []
    committed_paths = _as_object(committed.get("paths", {}))
    generated_paths = _as_object(generated.get("paths", {}))
    for path, operations in committed_paths.items():
        if path not in generated_paths:
            breaking.append(f"removed path {path}")
            continue
        for method in _as_object(operations):
            if method not in _as_object(generated_paths[path]):
                breaking.append(f"removed operation {method.upper()} {path}")
    committed_schemas = (
        _as_object(_child(committed.get("components", {}), "schemas"))
        if isinstance(committed.get("components"), dict)
        else {}
    )
    generated_schemas = (
        _as_object(_child(generated.get("components", {}), "schemas"))
        if isinstance(generated.get("components"), dict)
        else {}
    )
    for name, schema in committed_schemas.items():
        if name not in generated_schemas:
            breaking.append(f"removed schema {name}")
            continue
        committed_fields = _as_object(_as_object(schema).get("properties", {}))
        generated_fields = _as_object(_as_object(generated_schemas[name]).get("properties", {}))
        for field, field_schema in committed_fields.items():
            if field not in generated_fields:
                breaking.append(f"removed field {name}.{field}")
                continue
            committed_values = _as_object(field_schema).get("enum")
            if isinstance(committed_values, list):
                generated_values = _as_object(generated_fields[field]).get("enum", [])
                for value in committed_values:
                    if value not in _as_list(generated_values):
                        breaking.append(f"removed enum value {name}.{field} = {value!r}")
    return breaking


def test_committed_schema_matches_the_generated_one(tmp_path: Path) -> None:
    """engine/openapi.json is the accepted API contract.

    Any drift fails here. An intended change regenerates the file; a
    breaking removal additionally needs an accepted-breaking-changes.md
    entry (see test_committed_schema_removals_are_accepted).
    """
    committed_path = Path(__file__).parents[2] / "openapi.json"
    committed = cast(JsonObject, json.loads(committed_path.read_text(encoding="utf-8")))
    generated = _openapi(tmp_path)
    if committed == generated:
        return
    breaking = _breaking_changes(committed, generated)
    detail = (
        "Breaking removals:\n" + "\n".join(f"  - {item}" for item in breaking)
        if breaking
        else "No breaking removals (paths, fields or enum values)."
    )
    raise AssertionError(
        "engine/openapi.json differs from the schema the engine generates.\n"
        f"{detail}\n"
        "If this change is intended, run "
        "`uv run python scripts/generate_openapi.py` from engine/ and commit "
        "the regenerated openapi.json with the change. Regenerating alone "
        "does not accept a breaking removal: list it with a reason in "
        "engine/accepted-breaking-changes.md."
    )


def test_breaking_changes_report_removals_not_additions() -> None:
    committed: JsonObject = {
        "paths": {"/v1/a": {"get": {}, "delete": {}}, "/v1/b": {"get": {}}},
        "components": {
            "schemas": {
                "Thing": {
                    "properties": {
                        "name": {"type": "string"},
                        "kind": {"enum": ["one", "two"]},
                        "gone": {"type": "string"},
                    }
                },
                "Removed": {"properties": {}},
            }
        },
    }
    generated: JsonObject = {
        "paths": {"/v1/a": {"get": {}}, "/v1/c": {"post": {}}},
        "components": {
            "schemas": {
                "Thing": {
                    "properties": {
                        "name": {"type": "string"},
                        "kind": {"enum": ["one", "three"]},
                        "added": {"type": "string"},
                    }
                }
            }
        },
    }
    assert _breaking_changes(committed, generated) == [
        "removed operation DELETE /v1/a",
        "removed path /v1/b",
        "removed enum value Thing.kind = 'two'",
        "removed field Thing.gone",
        "removed schema Removed",
    ]


def _accepted_removals(text: str) -> set[str]:
    """Removals listed in accepted-breaking-changes.md, each with a reason.

    One per line: ``- <removal> — <reason>``. A line without a reason does
    not accept anything.
    """
    accepted: set[str] = set()
    for line in text.splitlines():
        if not line.startswith("- "):
            continue
        removal, separator, reason = line[2:].partition(" — ")
        if separator and removal.strip() and reason.strip():
            accepted.add(removal.strip())
    return accepted


def _unaccepted_removals(
    previous: JsonObject, committed: JsonObject, accepted_text: str
) -> list[str]:
    accepted = _accepted_removals(accepted_text)
    return [item for item in _breaking_changes(previous, committed) if item not in accepted]


def _git(repo: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)


def _previous_committed_schema() -> JsonObject | None:
    """engine/openapi.json on origin/main, or None before it first lands there.

    A missing origin/main ref fails instead of skipping the check: CI needs
    a full-history checkout (fetch-depth 0), and a local run needs a fetch.
    """
    repo = Path(__file__).parents[3]
    ref = _git(repo, ["rev-parse", "--verify", "--quiet", "origin/main"])
    assert ref.returncode == 0, (
        "origin/main is missing, so the OpenAPI removal check cannot run. "
        "Fetch it (`git fetch origin main`), or check out with full history in CI."
    )
    listed = _git(repo, ["ls-tree", "--name-only", "origin/main", "engine/openapi.json"])
    assert listed.returncode == 0, f"git ls-tree failed: {listed.stderr.strip()}"
    if not listed.stdout.strip():
        return None
    shown = _git(repo, ["show", "origin/main:engine/openapi.json"])
    assert shown.returncode == 0, f"git show failed: {shown.stderr.strip()}"
    return cast(JsonObject, json.loads(shown.stdout))


def test_committed_schema_removals_are_accepted() -> None:
    """Regenerating openapi.json does not by itself accept a breaking removal.

    Removals against the previous committed schema (origin/main) must be
    listed with a reason in engine/accepted-breaking-changes.md.
    """
    previous = _previous_committed_schema()
    if previous is None:
        return  # The contract has not landed on origin/main yet.
    engine_dir = Path(__file__).parents[2]
    committed = cast(
        JsonObject, json.loads((engine_dir / "openapi.json").read_text(encoding="utf-8"))
    )
    accepted_text = (engine_dir / "accepted-breaking-changes.md").read_text(encoding="utf-8")
    unaccepted = _unaccepted_removals(previous, committed, accepted_text)
    assert not unaccepted, (
        "Breaking removals from the committed OpenAPI schema are not accepted:\n"
        + "\n".join(f"  - {item}" for item in unaccepted)
        + "\nTo accept one explicitly, add a line to "
        "engine/accepted-breaking-changes.md: '- <removal> — <reason>'."
    )


def test_a_listed_removal_passes_and_an_unlisted_one_fails() -> None:
    previous: JsonObject = {
        "paths": {"/v1/old": {"get": {}}, "/v1/older": {"get": {}}, "/v1/kept": {"get": {}}},
        "components": {"schemas": {}},
    }
    committed: JsonObject = {
        "paths": {"/v1/kept": {"get": {}}, "/v1/new": {"post": {}}},
        "components": {"schemas": {}},
    }
    accepted = "- removed path /v1/old — replaced by /v1/new\n- removed path /v1/older\n"
    # /v1/old is listed with a reason and passes; /v1/older is listed
    # without one, so it does not count as accepted.
    assert _unaccepted_removals(previous, committed, accepted) == ["removed path /v1/older"]
