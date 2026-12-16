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
from upgrade_runs import RunHistory, history_from_json, history_to_json

MANIFEST_VERSION = 4

# What the smoke cannot cover, printed as skip lines by verify.
SKIPS = [
    "attachments: no attachment API yet (task 248), so none can be seeded",
    "push tokens and push_environment: in no API reply",
    "vault entries: not seeded; no vault API or helper in the smoke",
    "device last_seen_at and current: in-memory and caller-relative, not stored data",
    "schedule blocked: derived from the running provider, which differs per phase",
    "settings from the environment or defaults: only settings.json values are compared",
    "policy challenges: the challenges route is write-only, and none are seeded",
]


@dataclass(frozen=True)
class Conversation:
    """One conversation row and its message rows, in the order served."""

    row: JsonObject
    messages: list[JsonObject]


@dataclass(frozen=True)
class Policy:
    revision: int
    choices: dict[str, str]
    # Never ask mode (task 830); absent on an older engine reads false.
    never_ask: bool = False


@dataclass(frozen=True)
class Manifest:
    engine_version: JsonObject
    conversations: list[Conversation]
    approvals: list[JsonObject]
    policy: Policy
    goals: list[JsonObject]
    ideas: list[JsonObject]
    schedules: list[JsonObject]
    devices: list[JsonObject]
    settings_file: dict[str, Json]
    settings_problem: str | None
    memory_sha256: dict[str, str]
    report_body: JsonObject | None
    report_row: JsonObject | None
    report_screenshot_sha256: str | None
    skips: list[str]
    run_history: RunHistory


def row_id(row: JsonObject) -> str:
    value = row.get("id")
    return str(value)


def _short(value: Json) -> str:
    rendered = repr(value)
    return rendered if len(rendered) <= 80 else rendered[:77] + "..."


def _value_differences(path: str, before: Json, now: Json) -> tuple[list[str], set[str]]:
    """Compare one value type-strictly, recursing into objects and lists.

    Returns (problems, fields only the new value has). Python ``==``
    would pass ``enabled: 1`` for ``true`` and ``2.0`` for ``2``, which
    the Swift decoder rejects (task 364 re-check N3): bool is not int
    and int is not float here. A key only the new engine serves, at
    any depth, is an added field, not a problem.
    """
    problems: list[str] = []
    added_fields: set[str] = set()
    if isinstance(before, dict) and isinstance(now, dict):
        for key, value in before.items():
            child = f"{path}.{key}" if path else key
            if key not in now:
                problems.append(f"field {child} is gone (was {_short(value)})")
            else:
                found, added = _value_differences(child, value, now[key])
                problems += found
                added_fields |= added
        added_fields |= {f"{path}.{key}" if path else key for key in set(now) - set(before)}
    elif isinstance(before, list) and isinstance(now, list):
        if len(before) != len(now):
            problems.append(f"field {path} changed length {len(before)} -> {len(now)}")
        else:
            for index, (old, new) in enumerate(zip(before, now, strict=True)):
                found, added = _value_differences(f"{path}[{index}]", old, new)
                problems += found
                added_fields |= added
    elif type(before) is not type(now) or before != now:
        problems.append(f"field {path} changed {_short(before)} -> {_short(now)}")
    return problems, added_fields


def row_differences(before: list[JsonObject], now: list[JsonObject]) -> tuple[list[str], list[str]]:
    """Compare two row sets by id: (problems, fields only the new rows have).

    Every field of a seeded row must survive with the same value and
    type; a row added or lost, a field removed or changed, is a problem
    naming the id and field. A field only the new engine serves, at any
    depth, is listed apart.
    """
    problems: list[str] = []
    added_fields: set[str] = set()
    seen: set[str] = set()
    for row in now:
        if row_id(row) in seen:
            problems.append(f"id {row_id(row)} served twice")
        seen.add(row_id(row))
    now_by_id = {row_id(row): row for row in now}
    before_ids = {row_id(row) for row in before}
    for row in before:
        current = now_by_id.get(row_id(row))
        if current is None:
            problems.append(f"id {row_id(row)} is gone")
            continue
        row_problems, row_added = _value_differences("", row, current)
        problems += [f"id {row_id(row)}: {problem}" for problem in row_problems]
        added_fields |= row_added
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
            "never_ask": manifest.policy.never_ask,
        },
        "goals": list[Json](manifest.goals),
        "ideas": list[Json](manifest.ideas),
        "schedules": list[Json](manifest.schedules),
        "devices": list[Json](manifest.devices),
        "settings_file": dict(manifest.settings_file),
        "settings_problem": manifest.settings_problem,
        "memory_sha256": dict[str, Json](manifest.memory_sha256),
        "report_body": manifest.report_body,
        "report_row": manifest.report_row,
        "report_screenshot_sha256": manifest.report_screenshot_sha256,
        "skips": list[Json](manifest.skips),
        "run_history": history_to_json(manifest.run_history),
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
            revision=integer(policy, "revision"),
            choices=text_map(field(policy, "choices")),
            never_ask=policy.get("never_ask") is True,
        ),
        goals=objects(field(item, "goals")),
        ideas=objects(field(item, "ideas")),
        schedules=objects(field(item, "schedules")),
        devices=objects(field(item, "devices")),
        settings_file=as_object(field(item, "settings_file")),
        settings_problem=optional_text(item, "settings_problem"),
        memory_sha256=text_map(field(item, "memory_sha256")),
        report_body=optional_object(item, "report_body"),
        report_row=optional_object(item, "report_row"),
        report_screenshot_sha256=optional_text(item, "report_screenshot_sha256"),
        skips=text_list(field(item, "skips")),
        run_history=history_from_json(field(item, "run_history")),
    )


def conversation_ids(manifest: Manifest) -> list[str]:
    return [text(item.row, "id") for item in manifest.conversations]
