"""A failed durable enqueue cannot lose a slot or leave a partial run."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.api.scheduled_queue import ScheduledQueue
from maxd.schedules.due import DueSlot
from maxd.schedules.models import SchedulePatch, ScheduleSpec
from maxd.store import connect, initialize_database
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue


def _scheduled(path: Path) -> MessageRun:
    at = datetime.fromisoformat("2026-12-10T09:00:00Z")
    schedule = ScheduleStore(path).create(
        ScheduleSpec(prompt="Summarize", kind="once", run_at=at, approval_mode="full_auto"),
        datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
    )
    return MessageRun(None, schedule.prompt, schedule.provider, "full_auto", DueSlot(schedule, at))


def test_a_failed_insert_does_not_consume_the_slot(tmp_path: Path) -> None:
    db = tmp_path / "test.sqlite"
    initialize_database(db)
    message = _scheduled(db)
    with closing(connect(db)) as conn, conn:
        conn.execute("""
            CREATE TRIGGER reject_run BEFORE INSERT ON runs
            BEGIN SELECT RAISE(ABORT, 'fixture: reject run'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="fixture: reject run"):
        enqueue(db, message)
    with closing(connect(db)) as conn, conn:
        assert conn.execute("SELECT last_slot FROM schedules").fetchall() == [(None,)]
        # The one conversation is the dedicated home chat created
        # with the schedule (task 566); the failed claim added none.
        assert conn.execute("SELECT COUNT(*) FROM conversations").fetchone() == (1,)
        assert conn.execute("SELECT COUNT(*) FROM messages").fetchone() == (0,)
        conn.execute("DROP TRIGGER reject_run")
    assert enqueue(db, message) is not None
    assert enqueue(db, message) is None


def test_a_queued_snapshot_cannot_run_after_the_schedule_is_disabled(tmp_path: Path) -> None:
    db = tmp_path / "test.sqlite"
    initialize_database(db)
    message = _scheduled(db)
    assert message.due is not None
    ScheduleStore(db).patch(
        message.due.schedule.id,
        SchedulePatch(enabled=False),
        datetime(2026, 12, 10, 9, 0, tzinfo=UTC),
    )
    assert enqueue(db, message) is None


def test_replay_binding_belongs_to_the_original_claim_only(tmp_path: Path) -> None:
    """Merging home-chat scheduling must not replay later or recovered slots."""
    db = tmp_path / "test.sqlite"
    initialize_database(db)
    due = _scheduled(db).due
    assert due is not None
    queue = ScheduledQueue(2, lambda _due: None, lambda: False, lambda: False)
    queue.track("original", due)
    queue.track("recovered")
    assert queue.take_due("recovered") is None
    assert queue.take_due("original") == due
    assert queue.take_due("original") is None
    queue.track("cancelled", due)
    queue.ended("cancelled")
    assert queue.take_due("cancelled") is None
