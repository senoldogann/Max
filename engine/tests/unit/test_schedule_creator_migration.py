"""The task 326 migration: who created a schedule, and from which chat."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from maxd.store import ConversationStore
from maxd.store.db import connect, initialize_database
from maxd.store.goals import ScheduleStore
from maxd.store.migrations import MIGRATIONS

#: The creator migration is the last one; the database stops just before it.
_BEFORE_CREATOR = len(MIGRATIONS) - 1


def _old_database(path: Path) -> None:
    """A database one migration short, holding one schedule the owner made."""
    with closing(connect(path)) as connection, connection:
        for step in MIGRATIONS[:_BEFORE_CREATOR]:
            connection.executescript(step)
        connection.execute(f"PRAGMA user_version={_BEFORE_CREATOR}")
        connection.execute(
            """INSERT INTO schedules (id, prompt, kind, cron, timezone, needs_desktop,
               approval_mode, provider, enabled, created_at)
               VALUES ('old', 'Check the inbox', 'cron', '0 9 * * 1', 'UTC', 0,
               'ask_risky', 'claude-subscription', 1, '2026-12-01T00:00:00+00:00')"""
        )


def test_an_older_schedule_reads_as_the_owners(tmp_path: Path) -> None:
    db = tmp_path / "maxd.sqlite3"
    _old_database(db)
    initialize_database(db)
    schedule = ScheduleStore(db).get("old")
    assert schedule is not None
    assert schedule.created_by == "owner"
    assert schedule.source_conversation_id is None
    assert "source_conversation_id" not in schedule.model_dump(mode="json")


def test_only_owner_or_agent_is_stored(tmp_path: Path) -> None:
    db = tmp_path / "maxd.sqlite3"
    _old_database(db)
    initialize_database(db)
    with closing(connect(db)) as connection, pytest.raises(sqlite3.IntegrityError):
        connection.execute("UPDATE schedules SET created_by = 'someone' WHERE id = 'old'")


def test_deleting_the_source_chat_keeps_the_schedule(tmp_path: Path) -> None:
    db = tmp_path / "maxd.sqlite3"
    _old_database(db)
    initialize_database(db)
    chat = ConversationStore(db).create_conversation("chat")
    with closing(connect(db)) as connection, connection:
        connection.execute(
            "UPDATE schedules SET created_by = 'agent', source_conversation_id = ?"
            " WHERE id = 'old'",
            (chat.id,),
        )
        connection.execute("DELETE FROM conversations WHERE id = ?", (chat.id,))
    schedule = ScheduleStore(db).get("old")
    assert schedule is not None
    assert schedule.created_by == "agent"
    assert schedule.source_conversation_id is None
