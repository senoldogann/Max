"""The upgrade test's manifest: what the seeded engine held (task 364).

Pure data and its JSON form. The seed writes it before the upgrade and the
verify step compares a fresh snapshot of the upgraded engine with it.
"""

import hashlib
import json
from dataclasses import dataclass

from upgrade_json import (
    Json,
    JsonObject,
    as_object,
    field,
    flag_list,
    integer,
    objects,
    optional_object,
    optional_text,
    text,
    text_list,
    text_map,
)


@dataclass(frozen=True)
class ConversationDigest:
    id: str
    messages: int
    transcript_sha256: str


@dataclass(frozen=True)
class Counts:
    conversations: int
    messages: int
    goals: int
    schedules: int
    devices: int


@dataclass(frozen=True)
class Policy:
    revision: int
    choices: dict[str, str]


@dataclass(frozen=True)
class Device:
    id: int
    name: str
    kind: str


@dataclass(frozen=True)
class Manifest:
    version: JsonObject
    conversations: list[ConversationDigest]
    counts: Counts
    approvals: dict[str, list[str]]
    policy: Policy
    goals_sha256: str
    schedules_sha256: str
    schedules_enabled: list[bool]
    memory_sha256: dict[str, str]
    devices: list[Device]
    report_id: str
    attachments: str


def canonical_hash(value: Json) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def transcript(messages: list[JsonObject]) -> list[Json]:
    """What a message must keep across an upgrade; ids and timestamps are left out."""
    rows: list[Json] = []
    for message in messages:
        failure = optional_object(message, "failure")
        rows.append(
            {
                "role": text(message, "role"),
                "text": text(message, "text"),
                "run_state": optional_text(message, "run_state"),
                "failure": None if failure is None else optional_text(failure, "code"),
            }
        )
    return rows


def digest_by_id(rows: list[JsonObject], keys: tuple[str, ...]) -> str:
    """Hash the given fields of every row, ordered by the row's string id."""
    picked = sorted(({key: field(row, key) for key in keys} for row in rows), key=_row_id)
    return canonical_hash(list[Json](picked))


def _row_id(row: JsonObject) -> str:
    return text(row, "id")


def manifest_to_json(manifest: Manifest) -> JsonObject:
    return {
        "version": manifest.version,
        "conversations": [
            {"id": item.id, "messages": item.messages, "transcript_sha256": item.transcript_sha256}
            for item in manifest.conversations
        ],
        "counts": {
            "conversations": manifest.counts.conversations,
            "messages": manifest.counts.messages,
            "goals": manifest.counts.goals,
            "schedules": manifest.counts.schedules,
            "devices": manifest.counts.devices,
        },
        "approvals": {key: list[Json](ids) for key, ids in manifest.approvals.items()},
        "policy": {
            "revision": manifest.policy.revision,
            "choices": dict[str, Json](manifest.policy.choices),
        },
        "goals_sha256": manifest.goals_sha256,
        "schedules_sha256": manifest.schedules_sha256,
        "schedules_enabled": list[Json](manifest.schedules_enabled),
        "memory_sha256": dict[str, Json](manifest.memory_sha256),
        "devices": [
            {"id": device.id, "name": device.name, "kind": device.kind}
            for device in manifest.devices
        ],
        "report_id": manifest.report_id,
        "attachments": manifest.attachments,
    }


def manifest_from_json(value: Json) -> Manifest:
    item = as_object(value)
    counts = as_object(field(item, "counts"))
    policy = as_object(field(item, "policy"))
    return Manifest(
        version=as_object(field(item, "version")),
        conversations=[
            ConversationDigest(
                id=text(row, "id"),
                messages=integer(row, "messages"),
                transcript_sha256=text(row, "transcript_sha256"),
            )
            for row in objects(field(item, "conversations"))
        ],
        counts=Counts(
            conversations=integer(counts, "conversations"),
            messages=integer(counts, "messages"),
            goals=integer(counts, "goals"),
            schedules=integer(counts, "schedules"),
            devices=integer(counts, "devices"),
        ),
        approvals={key: text_list(ids) for key, ids in as_object(field(item, "approvals")).items()},
        policy=Policy(
            revision=integer(policy, "revision"), choices=text_map(field(policy, "choices"))
        ),
        goals_sha256=text(item, "goals_sha256"),
        schedules_sha256=text(item, "schedules_sha256"),
        schedules_enabled=flag_list(field(item, "schedules_enabled")),
        memory_sha256=text_map(field(item, "memory_sha256")),
        devices=[
            Device(id=integer(row, "id"), name=text(row, "name"), kind=text(row, "kind"))
            for row in objects(field(item, "devices"))
        ],
        report_id=text(item, "report_id"),
        attachments=text(item, "attachments"),
    )
