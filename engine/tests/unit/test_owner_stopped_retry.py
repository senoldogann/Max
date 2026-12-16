"""Task 800: an explicit owner stop spends only the automatic retry."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.providers.base import Error, ToolCall
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import RunStore, connect, db, migrations
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.run_resume import (
    claim_manual_resume,
    claim_scheduled_retry,
    create_retry_run,
    load_cut_off,
    pending_retries,
    resumable_context_ids,
    scheduled_cut_off_candidates,
)
from maxd.store.stop_scheduled_retries import stop_scheduled_retries

_MIGRATION = "_run_resume_owner_stopped"


def _now() -> datetime:
    return datetime.now(UTC)


def _cut_off(settings: Settings, now: datetime, error: Error, outward: bool) -> str:
    store = RunStore(settings.database_path)
    store.initialize()
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt="Synthetic inbox check", kind="once", run_at=now),
        now - timedelta(minutes=5),
    )
    run = enqueue(
        settings.database_path,
        MessageRun(
            None,
            schedule.prompt,
            schedule.provider,
            schedule.approval_mode,
            DueSlot(schedule, now),
            kind="scheduled",
        ),
    )
    assert run is not None
    if outward:
        store.append_event(run.id, ToolCall("1", "desktop_act"))
    assert store.try_end_run(run.id, error)
    return run.id


def _shape(conn: sqlite3.Connection) -> list[list[tuple[object, ...]]]:
    index_entries = conn.execute("PRAGMA index_list(run_resumes)").fetchall()
    return [
        conn.execute("PRAGMA table_info(run_resumes)").fetchall(),
        conn.execute("PRAGMA foreign_key_list(run_resumes)").fetchall(),
        index_entries,
        *[
            conn.execute("SELECT * FROM pragma_index_xinfo(?)", (row[1],)).fetchall()
            for row in index_entries
        ],
    ]


def _rows(conn: sqlite3.Connection) -> list[tuple[object, ...]]:
    return conn.execute("SELECT * FROM run_resumes ORDER BY original_run_id").fetchall()


def test_owner_stop_migration_preserves_rows_constraints_and_indexes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 800 review: expand only the skip CHECK, on an existing store."""
    settings = Settings(data_dir=tmp_path)
    now = _now()
    previous = tuple(m for m in migrations.KEYED if not m.id.endswith(_MIGRATION))
    with monkeypatch.context() as earlier:
        earlier.setattr(migrations, "KEYED", previous)
        RunStore(settings.database_path).initialize()
        old_version = migrations.known_count()
        error = Error("timed_out", "Synthetic timeout")
        manual = _cut_off(settings, now, error, False)
        assert claim_manual_resume(
            settings.database_path, manual, "Keep manual note", settings.provider
        )
        skipped = _cut_off(settings, now, error, False)
        assert claim_scheduled_retry(settings.database_path, skipped, "Keep old skip", now)
        pending = _cut_off(settings, now, error, False)
        assert claim_scheduled_retry(settings.database_path, pending, "Keep due time", now)

    with closing(connect(settings.database_path)) as conn:
        with conn:
            conn.execute(
                "UPDATE run_resumes SET skipped='chat_moved_on' WHERE original_run_id=?",
                (skipped,),
            )
        old_rows = _rows(conn)
        old_shape = _shape(conn)
        db.migrate(conn)
        assert _rows(conn) == old_rows
        assert _shape(conn) == old_shape
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        with conn:
            conn.execute(
                "UPDATE run_resumes SET skipped='owner_stopped' WHERE original_run_id=?",
                (pending,),
            )
        assert conn.execute("PRAGMA user_version").fetchone() == (old_version + 1,)
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"), conn:
            conn.execute("UPDATE run_resumes SET skipped='not_a_reason'")
        with monkeypatch.context() as earlier:
            earlier.setattr(migrations, "KEYED", previous)
            with pytest.raises(db.NewerDatabaseError, match="newer than this maxd knows"):
                db.migrate(conn)


def test_old_retry_readers_leave_an_owner_stop_spent_but_manual_resume_can_adopt(
    tmp_path: Path,
) -> None:
    """Task 800 review: the old skip contract stays, but the owner may continue."""
    settings = Settings(data_dir=tmp_path)
    now = _now()
    run_id = _cut_off(settings, now, Error("timed_out", "Synthetic timeout"), False)
    assert claim_scheduled_retry(settings.database_path, run_id, "Stale retry note", now)
    with closing(connect(settings.database_path)) as conn, conn:
        conn.execute(
            "UPDATE run_resumes SET skipped='owner_stopped' WHERE original_run_id=?", (run_id,)
        )

    assert pending_retries(settings.database_path) == []
    assert create_retry_run(settings.database_path, run_id) == ("gone", None)
    assert scheduled_cut_off_candidates(settings.database_path, now - timedelta(hours=1)) == []
    cut_off = load_cut_off(settings.database_path, run_id)
    assert cut_off is not None and cut_off.eligible and not cut_off.automatic_eligible
    assert resumable_context_ids(settings.database_path, [run_id]) == {run_id}
    resumed = claim_manual_resume(settings.database_path, run_id, cut_off.note, settings.provider)
    assert resumed is not None
    assert (
        claim_manual_resume(settings.database_path, run_id, "Duplicate", settings.provider) is None
    )
    with closing(connect(settings.database_path)) as conn:
        row = conn.execute(
            "SELECT kind,new_run_id,skipped,due_at,note FROM run_resumes WHERE original_run_id=?",
            (run_id,),
        ).fetchone()
        assert row == ("manual", resumed, None, None, cut_off.note)
    assert pending_retries(settings.database_path) == []


def test_stop_spends_old_claims_and_only_eligible_snapshot_runs(tmp_path: Path) -> None:
    """Task 800: cover a watchdog whose terminal write won but whose claim failed."""
    settings = Settings(data_dir=tmp_path)
    path, provider, now = settings.database_path, settings.provider, _now()
    error = Error("timed_out", "Synthetic timeout")
    pending = _cut_off(settings, now, error, False)
    moved = _cut_off(settings, now, error, False)
    missing = _cut_off(settings, now, error, False)
    outward = _cut_off(settings, now, error, True)
    held = _cut_off(settings, now, Error("owner_hold_expired", "Hold expired"), False)
    assert claim_scheduled_retry(path, pending, "Pending note", now)
    assert claim_scheduled_retry(path, moved, "Old skip", now)
    with closing(connect(path)) as conn, conn:
        conn.execute(
            "UPDATE run_resumes SET skipped='chat_moved_on' WHERE original_run_id=?", (moved,)
        )
    manual_candidates = resumable_context_ids(path, [pending, moved, missing, outward, held])
    assert manual_candidates == {missing, outward, held}
    assert set(stop_scheduled_retries(path, (missing, outward, held), provider, now)) == {
        pending,
        missing,
    }
    assert pending_retries(path) == []
    with closing(connect(path)) as conn:
        skipped = dict(conn.execute("SELECT original_run_id, skipped FROM run_resumes"))
        assert skipped == {
            pending: "owner_stopped",
            missing: "owner_stopped",
            moved: "chat_moved_on",
        }
    assert claim_manual_resume(path, moved, "Do not replace an older outcome", provider) is None
    assert stop_scheduled_retries(path, (missing, outward, held), provider, now) == ()


def test_failed_stop_transaction_keeps_every_pending_claim(tmp_path: Path) -> None:
    """Task 800: a failed tombstone insert must roll back earlier cancellation writes."""
    settings = Settings(data_dir=tmp_path)
    path, provider, now = settings.database_path, settings.provider, _now()
    error = Error("timed_out", "Synthetic timeout")
    pending = _cut_off(settings, now, error, False)
    missing = _cut_off(settings, now, error, False)
    assert claim_scheduled_retry(path, pending, "Pending note", now)
    before = pending_retries(path)
    with closing(connect(path)) as conn, conn:
        conn.execute(
            "CREATE TRIGGER reject_stop BEFORE INSERT ON run_resumes"
            " WHEN NEW.skipped = 'owner_stopped' BEGIN"
            " SELECT RAISE(ABORT, 'stop write failed'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="stop write failed"):
        stop_scheduled_retries(path, (missing,), provider, now)
    assert pending_retries(path) == before
    assert missing in scheduled_cut_off_candidates(path, now - timedelta(hours=1))
