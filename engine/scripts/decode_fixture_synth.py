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

from decode_fixture_schema import (
    FixtureShapeError,
    as_fixture_object,
    declares_slot,
    item_rows,
    schema_row,
)
from decode_fixture_table import (
    ENUM_SLOTS,
    EVENT_SLOTS,
    POLICY_ERROR_CODES,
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
    "reply_to": {"message_id": "fixture-message"},
    "item": {"id": "fixture-reply-item"},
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
    bodies: dict[str, Json],
    types: dict[str, str],
    openapi: JsonObject,
    out: Path,
    *,
    reference_openapi: JsonObject | None = None,
    omitted_gets: frozenset[str] = frozenset(),
) -> tuple[list[Entry], dict[str, dict[str, str]]]:
    """One fixture per enum value no live fixture carries, plus the
    coverage map naming the fixture that carries each value."""
    entries: list[Entry] = []
    coverage: dict[str, dict[str, str]] = {}
    for slot in ENUM_SLOTS:
        if slot.fixture in omitted_gets:
            continue
        name = f"{slot.fixture} {slot.field}"
        if (
            reference_openapi is not None
            and declares_slot(reference_openapi, slot)
            and not declares_slot(openapi, slot)
        ):
            present = set(field_values(bodies[slot.fixture], slot.field))
            live = {value: slot.fixture for value in slot.values if value in present}
            missing = [value for value in slot.values if value not in present]
            if missing:
                print(f"omitted synthetic baseline slot {name}: {', '.join(missing)}")
            if live:
                coverage[name] = live
        else:
            coverage[name] = _cover_slot(slot, bodies, types, openapi, out, entries)
    return entries, coverage


def _with_item(body: Json, key: str, openapi: JsonObject) -> Json:
    """The messages body with its first message carrying one whole item of
    the type that declares ``key`` (task 883): a bare ``{key: value}``
    under ``items`` is no item any app decodes, and the seed stores none."""
    item = next((row for row in item_rows(openapi).values() if key in row), None)
    if item is None:
        raise FixtureShapeError(f"messages: no item type declares {key}")
    clone = copy.deepcopy(body)
    rows = clone if isinstance(clone, list) else [clone]
    first = as_fixture_object(rows[0] if rows else None, "messages", "[0]")
    first["items"] = [copy.deepcopy(item)]
    first["items_schema"] = 1
    return clone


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
            base = schema_row(openapi, slot.fixture)
        if isinstance(base, dict) and slot.field.startswith("[]."):
            rows: list[Json] = [base]
            base = rows
        if slot.fixture == "messages" and slot.field.startswith("[].items[]."):
            base = _with_item(base, slot.field.rsplit(".", 1)[-1], openapi)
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
                "categories": ["web_browsing", "send"],
                "title_key": "web_fetch_send",
                "ask_reason": "tainted",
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
