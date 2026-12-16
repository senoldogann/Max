"""Read the owner's data out of the store and the files for one export.

Thin adapter: every value is read here and handed to the pure archive
builder in ``archive.py``.
"""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import cast

from maxd.json_types import JsonObject, JsonValue
from maxd.memory.files import MemoryFiles
from maxd.privacy.archive import ExportData
from maxd.schedules.models import GoalOut, ScheduleOut
from maxd.settings import SETTINGS, Settings
from maxd.store.conversations import ConversationStore, Message
from maxd.store.db import connect, initialize_database
from maxd.turn_location import decode_location


def _message(message: Message) -> JsonObject:
    exported: JsonObject = {
        "id": message.id,
        "role": message.role,
        "text": message.text,
        "created_at": message.created_at,
    }
    location = decode_location(message.location_json)
    if location is not None:
        exported["location"] = location.model_dump(mode="json")
    return exported


def export_chats(conversations: ConversationStore) -> list[JsonValue]:
    """Every chat that has a message, oldest first, each with its messages."""
    chats: list[JsonValue] = []
    for summary in conversations.list_conversations(None):
        chats.append(
            {
                "id": summary.id,
                "title": summary.title,
                "created_at": summary.created_at,
                "approval_mode": summary.approval_mode,
                "origin": summary.origin,
                "messages": [
                    _message(message) for message in conversations.list_messages(summary.id)
                ],
            }
        )
    return chats


def export_settings(settings: Settings) -> JsonObject:
    """The running settings, unmasked: this archive is the owner's own copy."""
    values: JsonObject = {}
    for spec in SETTINGS:
        value: JsonValue = getattr(settings, spec.key)
        values[spec.key] = value
    return values


def export_goals(goals: list[GoalOut]) -> list[JsonValue]:
    return [goal.model_dump(mode="json") for goal in goals]


def export_schedules(schedules: list[ScheduleOut]) -> list[JsonValue]:
    return [schedule.model_dump(mode="json") for schedule in schedules]


def export_chrome_history(database_path: Path) -> list[JsonValue]:
    """The imported Chrome history rows, newest first (task 680).

    The owner's own copy, like the settings: titles and addresses are
    in it, because they are the data being exported. A store without
    the table yet exports an empty list.
    """
    initialize_database(database_path)
    with closing(connect(database_path)) as connection:
        try:
            rows = cast(
                "list[tuple[str, str, str, int, str, str]]",
                connection.execute(
                    "SELECT url, title, last_visited_at, visit_count, imported_at,"
                    " source_profile FROM chrome_history ORDER BY last_visited_at DESC"
                ).fetchall(),
            )
        except sqlite3.OperationalError:
            return []
    return [
        {
            "url": url,
            "title": title,
            "last_visited_at": last_visited_at,
            "visit_count": visit_count,
            "imported_at": imported_at,
            "source_profile": source_profile,
        }
        for url, title, last_visited_at, visit_count, imported_at, source_profile in rows
    ]


def collect_export(
    settings: Settings,
    files: MemoryFiles,
    conversations: ConversationStore,
    goals: list[GoalOut],
    schedules: list[ScheduleOut],
    exported_at: datetime,
    engine_version: str,
) -> ExportData:
    """One export's values, read from the store and the memory files."""
    contents = files.read()
    return ExportData(
        exported_at=exported_at,
        engine_version=engine_version,
        chats=export_chats(conversations),
        soul=contents.soul,
        memory=contents.memory,
        identity=contents.identity,
        goals=export_goals(goals),
        schedules=export_schedules(schedules),
        settings=export_settings(settings),
        chrome_history=export_chrome_history(settings.database_path),
    )
