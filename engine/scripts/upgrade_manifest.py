"""The upgrade test's manifest: what the seeded engine held (task 364).

Pure data and its JSON form. The seed writes it before the upgrade and the
verify step compares a fresh snapshot of the upgraded engine with it.
Rows are stored whole, as the API returned them, so a difference can name
the first id and field that changed; fields a newer engine adds to a row
are reported, not failed, because a new response field is a compatible
change, while a changed or missing field is lost data.
"""

from dataclasses import dataclass

from upgrade_json import (
    Json,
    JsonObject,
    as_object,
    field,
    integer,
    objects,
    optional_object,
    optional_text,
    text,
    text_list,
    text_map,
)

MANIFEST_VERSION = 2


@dataclass(frozen=True)
class Conversation:
    """One conversation row and its message rows, in the order served."""

    row: JsonObject
    messages: list[JsonObject]


@dataclass(frozen=True)
class Policy:
    revision: int
    choices: dict[str, str]


@dataclass(frozen=True)
class Manifest:
    engine_version: JsonObject
    conversations: list[Conversation]
    approvals: list[JsonObject]
    policy: Policy
    goals: list[JsonObject]
    schedules: list[JsonObject]
    devices: list[JsonObject]
    settings_file: dict[str, Json]
    settings_problem: str | None
    memory_sha256: dict[str, str]
    report_body: JsonObject | None
    skips: list[str]


def row_id(row: JsonObject) -> str:
    value = row.get("id")
    return str(value)


def _short(value: Json) -> str:
    rendered = repr(value)
    return rendered if len(rendered) <= 80 else rendered[:77] + "..."


def row_differences(before: list[JsonObject], now: list[JsonObject]) -> tuple[list[str], list[str]]:
    """Compare two row sets by id: (problems, fields only the new rows have).

    Every field of a seeded row must survive with the same value; a row
    added or lost, a field removed or changed, is a problem naming the
    id and field. A field only the new engine serves is listed apart.
    """
    problems: list[str] = []
    added_fields: set[str] = set()
    now_by_id = {row_id(row): row for row in now}
    before_ids = {row_id(row) for row in before}
    for row in before:
        current = now_by_id.get(row_id(row))
        if current is None:
            problems.append(f"id {row_id(row)} is gone")
            continue
        for key, value in row.items():
            if key not in current:
                problems.append(f"id {row_id(row)}: field {key} is gone (was {_short(value)})")
            elif current[key] != value:
                problems.append(
                    f"id {row_id(row)}: field {key} changed {_short(value)} -> "
                    f"{_short(current[key])}"
                )
        added_fields |= set(current) - set(row)
    for row in now:
        if row_id(row) not in before_ids:
            problems.append(f"id {row_id(row)} appeared")
    return problems, sorted(added_fields)


def manifest_to_json(manifest: Manifest) -> JsonObject:
    return {
        "manifest_version": MANIFEST_VERSION,
        "engine_version": manifest.engine_version,
        "conversations": [
            {"row": item.row, "messages": list[Json](item.messages)}
            for item in manifest.conversations
        ],
        "approvals": list[Json](manifest.approvals),
        "policy": {
            "revision": manifest.policy.revision,
            "choices": dict[str, Json](manifest.policy.choices),
        },
        "goals": list[Json](manifest.goals),
        "schedules": list[Json](manifest.schedules),
        "devices": list[Json](manifest.devices),
        "settings_file": dict(manifest.settings_file),
        "settings_problem": manifest.settings_problem,
        "memory_sha256": dict[str, Json](manifest.memory_sha256),
        "report_body": manifest.report_body,
        "skips": list[Json](manifest.skips),
    }


def manifest_from_json(value: Json) -> Manifest:
    item = as_object(value)
    version = integer(item, "manifest_version")
    if version != MANIFEST_VERSION:
        raise ValueError(
            f"manifest version {version} is not supported (expected {MANIFEST_VERSION}); "
            "seed again with this script"
        )
    policy = as_object(field(item, "policy"))
    return Manifest(
        engine_version=as_object(field(item, "engine_version")),
        conversations=[
            Conversation(row=as_object(field(row, "row")), messages=objects(field(row, "messages")))
            for row in objects(field(item, "conversations"))
        ],
        approvals=objects(field(item, "approvals")),
        policy=Policy(
            revision=integer(policy, "revision"), choices=text_map(field(policy, "choices"))
        ),
        goals=objects(field(item, "goals")),
        schedules=objects(field(item, "schedules")),
        devices=objects(field(item, "devices")),
        settings_file=as_object(field(item, "settings_file")),
        settings_problem=optional_text(item, "settings_problem"),
        memory_sha256=text_map(field(item, "memory_sha256")),
        report_body=optional_object(item, "report_body"),
        skips=text_list(field(item, "skips")),
    )


def conversation_ids(manifest: Manifest) -> list[str]:
    return [text(item.row, "id") for item in manifest.conversations]
