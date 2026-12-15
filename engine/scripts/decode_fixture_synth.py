"""Synthesised decode fixtures: enum values and error pairs.

A value the seeded engine does not produce live still needs a
fixture the app decodes, so the capture clones the slot's base
fixture, sets the field to the missing value, and marks the result
synthesised in the manifest. When the base fixture has no row to
clone (an empty feed, no active run), the row is built from the
schema's required fields instead. Either way the fixture is marked:
synthesised coverage proves the app can read the value, never that
the engine sends it.
"""

import copy
import json
import re
from pathlib import Path

from decode_fixture_table import (
    ENUM_SLOTS,
    EVENT_SLOTS,
    POLICY_ERROR_CODES,
    ROUTES,
    RUN_ERROR_CODES,
    RUN_ERROR_PAIRS,
    EnumSlot,
)
from upgrade_json import Json, JsonObject

Entry = dict[str, Json]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def field_values(body: Json, field: str) -> list[str]:
    """Every string the field holds in a fixture body."""
    parts = _field_parts(field)
    rows: list[Json] = [body]
    for part in parts:
        found: list[Json] = []
        for row in rows:
            if isinstance(row, list):
                found.extend(item.get(part) for item in row if isinstance(item, dict))
            elif isinstance(row, dict):
                found.append(row.get(part))
        rows = found
    values: list[str] = []
    for row in rows:
        if isinstance(row, str):
            values.append(row)
        elif isinstance(row, list):
            values.extend(item for item in row if isinstance(item, str))
    return values


class FixtureShapeError(ValueError):
    """A fixture body does not have the shape a synthesised value needs."""


# The nested objects a synthesised value may need, with the required
# siblings each one carries when the base fixture has none.
_SIBLINGS: dict[str, JsonObject] = {
    "failure": {"code": "transient", "message": "Synthesised failure.", "error_detail": None},
    "error_detail": {"required_provider": None, "configured_provider": None},
    "blocked": {"kind": "provider_mismatch", "configured_provider": "claude-subscription"},
    "refusal": {
        "reason": "blocked_by_policy",
        "title_key": "generic",
        "title_args": {"site": "", "app": "", "control": "", "goal": "", "file": ""},
    },
    "automation": {"bundle_id": "fixture.app"},
    # A run's step groups (task 539): one main-agent step.
    "groups": {"agent": 0},
    "steps": {
        **{"call_id": "fixture-call", "agent": 0, "depth": 0, "tool": "web_fetch"},
        **{"kind": "web_fetch", "outcome": "ok", "reason": None, "counts": {}},
        **{"target": None, "started_at": "2026-01-01T00:00:00+00:00", "duration_ms": None},
    },
    "attachments": {
        "id": "fixture-attachment",
        "name": "fixture",
        "byte_size": 0,
        "width": None,
        "height": None,
    },
}

# Nested fields that hold a list of objects: a synthesised value
# under one creates a one-row list, never a bare object.
_LIST_PARTS = {"attachments", "steps"}


def _field_parts(field: str) -> list[str]:
    return [part for part in re.split(r"\.|\[\]", field) if part]


def as_fixture_object(value: Json, fixture: str, path: str) -> JsonObject:
    """The value as a JSON object, or an error naming the fixture and path."""
    if isinstance(value, dict):
        return value
    raise FixtureShapeError(f"{fixture}: {path} is not an object: {json.dumps(value)[:200]}")


def _child_object(row: JsonObject, part: str, fixture: str, path: str) -> JsonObject:
    """The object at ``row[part]``: the object itself, a list's first
    row, or a new object where the field is missing or null."""
    child = row.get(part)
    if isinstance(child, list):
        first = child[0] if child else None
        if isinstance(first, dict):
            return first
        created: JsonObject = {}
        row[part] = [created]
        return created
    if child is None:
        created = {}
        row[part] = [created] if part in _LIST_PARTS else created
        return created
    return as_fixture_object(child, fixture, path)


def _parent(body: JsonObject, field: str, fixture: str) -> tuple[JsonObject, str, bool]:
    """The object holding the field's last component, creating the
    nested objects a synthesised value needs (a failure, an error
    detail, a blocked schedule) with their required siblings."""
    parts = _field_parts(field)
    row = body
    path = ""
    if field.startswith("[]."):
        rows = body.get("__rows__")
        first = rows[0] if isinstance(rows, list) and rows else None
        row = as_fixture_object(first, fixture, "[0]")
        path = "[]"
    for part in parts[:-1]:
        path = f"{path}.{part}"
        row = _child_object(row, part, fixture, path)
        for key, value in _SIBLINGS.get(part, {}).items():
            row.setdefault(key, value)
    return row, parts[-1], field.endswith("[]")


def _set_value(body: Json, field: str, value: str, fixture: str) -> Json:
    clone = copy.deepcopy(body)
    if isinstance(clone, list):
        wrapped: JsonObject = {"__rows__": clone}
        holder, key, is_list = _parent(wrapped, field, fixture)
    else:
        holder, key, is_list = _parent(as_fixture_object(clone, fixture, ""), field, fixture)
    holder[key] = [value] if is_list else value
    _waiting_summary(holder, key, value)
    return clone


def _waiting_summary(holder: JsonObject, key: str, value: str) -> None:
    # A waiting activity row without its approval summary does not
    # decode: the row would show the engine's English sentence.
    if key == "state" and value == "waiting":
        holder["approval_summary"] = "Fixture approval."


def _minimal(schema: Json, components: JsonObject, name: str) -> Json:
    """One minimal value a schema allows: required fields only."""
    if not isinstance(schema, dict):
        return None
    ref = schema.get("$ref")
    if isinstance(ref, str):
        return _minimal(components[ref.rsplit("/", 1)[-1]], components, name)
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        return enum[0]
    const = schema.get("const")
    if isinstance(const, str):
        return const
    any_of = schema.get("anyOf") or schema.get("oneOf")
    if isinstance(any_of, list) and any_of:
        for option in any_of:
            if isinstance(option, dict) and option.get("type") != "null":
                return _minimal(option, components, name)
        return None
    kind = schema.get("type")
    if kind == "array":
        return [_minimal(schema.get("items", {}), components, name)]
    if kind == "object" or "properties" in schema:
        properties = schema.get("properties")
        required = schema.get("required")
        row: JsonObject = {}
        if isinstance(properties, dict) and isinstance(required, list):
            for prop in required:
                if isinstance(prop, str) and prop in properties:
                    row[prop] = _minimal(properties[prop], components, prop)
        return row
    if kind == "integer" or kind == "number":
        return 0
    if kind == "boolean":
        return False
    # The app parses timestamp fields while decoding, format or not.
    if schema.get("format") == "date-time" or name == "time" or name.endswith("_at"):
        return "2026-01-01T00:00:00+00:00"
    return "fixture"


def _schema_row(openapi: JsonObject, fixture: str) -> Json:
    """A minimal row for a fixture whose live body has none, from the
    response schema of the route the fixture is named after."""
    paths = as_fixture_object(openapi.get("paths"), fixture, "openapi paths")
    components = as_fixture_object(openapi.get("components"), fixture, "openapi components")
    schemas = as_fixture_object(components.get("schemas"), fixture, "openapi schemas")
    route = next(item for item in ROUTES if item.name == fixture)
    where = f"openapi {route.method} {route.template}"
    operations = as_fixture_object(paths.get(route.template), fixture, where)
    operation = as_fixture_object(operations.get(route.method.lower()), fixture, where)
    responses = as_fixture_object(operation.get("responses"), fixture, f"{where} responses")
    for code in sorted(responses):
        if not code.startswith("2"):
            continue
        response = as_fixture_object(responses[code], fixture, f"{where} {code}")
        content = response.get("content")
        if isinstance(content, dict):
            media = content.get("application/json")
            if isinstance(media, dict) and "schema" in media:
                return _minimal(media["schema"], schemas, "")
    raise FixtureShapeError(f"{fixture}: no JSON response schema to synthesise from")


def _entry(name: str, route: str, swift_type: str, kind: str, source: str) -> Entry:
    return {
        "name": name,
        "file": f"{name}.json",
        "route": route,
        "swift_type": swift_type,
        "kind": kind,
        "source": source,
        "status": 200,
    }


def enum_fixtures(
    bodies: dict[str, Json], types: dict[str, str], openapi: JsonObject, out: Path
) -> tuple[list[Entry], dict[str, dict[str, str]]]:
    """One fixture per enum value no live fixture carries, plus the
    coverage map naming the fixture that carries each value."""
    entries: list[Entry] = []
    coverage: dict[str, dict[str, str]] = {}
    for slot in ENUM_SLOTS:
        coverage[f"{slot.fixture} {slot.field}"] = _cover_slot(
            slot, bodies, types, openapi, out, entries
        )
    return entries, coverage


def _cover_slot(
    slot: EnumSlot,
    bodies: dict[str, Json],
    types: dict[str, str],
    openapi: JsonObject,
    out: Path,
    entries: list[Entry],
) -> dict[str, str]:
    body = bodies[slot.fixture]
    present = set(field_values(body, slot.field))
    carried: dict[str, str] = {}
    for value in slot.values:
        if value in present:
            carried[value] = slot.fixture
            continue
        base = body
        if isinstance(base, list) and not base:
            base = _schema_row(openapi, slot.fixture)
        if isinstance(base, dict) and slot.field.startswith("[]."):
            rows: list[Json] = [base]
            base = rows
        name = f"synth-{slot.fixture}-{_slug(slot.field)}-{_slug(value)}"
        variant = _set_value(base, slot.field, value, slot.fixture)
        (out / f"{name}.json").write_text(json.dumps(variant, indent=2) + "\n")
        entries.append(
            _entry(
                name,
                f"enum {slot.fixture} {slot.field}={value}",
                types[slot.fixture],
                "json",
                "synthesised",
            )
        )
        carried[value] = name
    return carried


def _event_body(slot: EnumSlot, value: str) -> JsonObject:
    if slot.field == "type":
        bodies: dict[str, JsonObject] = {
            "started": {"type": "started"},
            "text_delta": {"type": "text_delta", "text": "Fixture."},
            "tool_call": {
                "type": "tool_call",
                "id": "call-1",
                "name": "fixture",
                "arguments_json": None,
            },
            "usage": {"type": "usage", "input_tokens": 1, "output_tokens": 1},
            "done": {"type": "done"},
            "error": {"type": "error", "code": "transient", "message": "Fixture."},
            "approval_requested": {
                "type": "approval_requested",
                "approval_id": "approval-1",
                "category": "send",
                "categories": ["send"],
                "summary": "Fixture.",
            },
            "approval_resolved": {
                "type": "approval_resolved",
                "approval_id": "approval-1",
                "status": "allowed",
            },
        }
        return bodies[value]
    if slot.field.startswith("error."):
        body: JsonObject = {"type": "error", "code": "transient", "message": "Fixture."}
        if slot.field == "error.code":
            body["code"] = value
        else:
            body["error_detail"] = {
                "kind": value,
                "required_provider": "claude-api",
                "configured_provider": "claude-subscription",
            }
        return body
    if slot.field.startswith("approval_requested."):
        return {
            "type": "approval_requested",
            "approval_id": "approval-1",
            "category": value,
            "categories": [value],
            "summary": "Fixture.",
        }
    return {
        "type": "approval_resolved",
        "approval_id": "approval-1",
        "status": value,
    }


def event_fixtures(out: Path) -> tuple[list[Entry], dict[str, dict[str, str]]]:
    entries: list[Entry] = []
    coverage: dict[str, dict[str, str]] = {}
    for slot in EVENT_SLOTS:
        carried: dict[str, str] = {}
        for value in slot.values:
            name = f"synth-event-{_slug(slot.field)}-{_slug(value)}"
            body = _event_body(slot, value)
            (out / f"{name}.json").write_text(json.dumps(body, indent=2) + "\n")
            entries.append(
                _entry(name, f"event {slot.field}={value}", "RunEvent", "event", "synthesised")
            )
            carried[value] = name
        coverage[f"run-events {slot.field}"] = carried
    return entries, coverage


def error_fixtures(out: Path) -> list[Entry]:
    """One fixture per formatted error code and code-and-detail pair,
    plus the HTTP error envelopes the app formats by name."""
    entries: list[Entry] = []
    for code in RUN_ERROR_CODES:
        name = f"error-{_slug(code)}"
        body: JsonObject = {"code": code, "message": "Engine fixture text.", "error_detail": None}
        (out / f"{name}.json").write_text(json.dumps(body, indent=2) + "\n")
        entries.append(
            _entry(name, f"run error {code}", "MessageFailureOut", "run_error", "synthesised")
        )
    for code, kind in RUN_ERROR_PAIRS:
        name = f"error-{_slug(code)}-{_slug(kind)}"
        detail: JsonObject = {
            "kind": kind,
            "required_provider": "claude-api",
            "configured_provider": "claude-subscription",
        }
        if kind == "quota":
            # The reset moment the app words the quota sentence with.
            detail["resets_at"] = 4102444800
        body = {"code": code, "message": "Engine fixture text.", "error_detail": detail}
        (out / f"{name}.json").write_text(json.dumps(body, indent=2) + "\n")
        # The quota sentence with a reset time arrived after the stable
        # tags: a baseline app does not word that pair, so its fixture is
        # only decoded, not checked for wording. MaxKit's own tests pin
        # the words.
        fixture_kind = "run_error_decode_only" if kind == "quota" else "run_error"
        entries.append(
            _entry(
                name,
                f"run error {code}/{kind}",
                "MessageFailureOut",
                fixture_kind,
                "synthesised",
            )
        )
    for code in POLICY_ERROR_CODES:
        name = f"http-error-{_slug(code)}"
        body = {"detail": {"code": code, "error": "Engine fixture text."}}
        (out / f"{name}.json").write_text(json.dumps(body, indent=2) + "\n")
        entry = _entry(name, f"policy error {code}", "PolicyFailure", "http_error", "synthesised")
        entry["status"] = 403
        entries.append(entry)
    name = "http-error-update-needed"
    body = {
        "detail": {
            "code": "api_version_mismatch",
            "error": "Engine fixture text.",
            "api_version": 0,
        }
    }
    (out / f"{name}.json").write_text(json.dumps(body, indent=2) + "\n")
    entry = _entry(name, "version refusal", "Void", "update_needed", "synthesised")
    entry["status"] = 426
    entries.append(entry)
    return entries
