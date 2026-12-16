"""Review state accessor (546 slice 3): slice 1's tables, read and
reserved. The DDL below is slice 1's migration, restated so this layer
tests against the shipped shape; the migration itself is slice 1's."""

import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from maxd.store.memory_review_state import MemoryReviewStateStore

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
DDL = """
CREATE TABLE memory_review_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_finished_at TEXT,
    loose_fingerprint TEXT
);
CREATE TABLE memory_review_days (
    day TEXT PRIMARY KEY NOT NULL,
    passes INTEGER NOT NULL DEFAULT 0 CHECK (passes >= 0),
    updated_at TEXT NOT NULL
);
"""


def _store(tmp_path: Path, seed: str | None = None) -> MemoryReviewStateStore:
    path = tmp_path / "maxd.sqlite3"
    with sqlite3.connect(path) as db:
        db.executescript(DDL)
        if seed is not None:
            db.execute("INSERT INTO memory_review_state VALUES (1, ?, NULL)", (seed,))
    return MemoryReviewStateStore(path)


def test_read_recreates_the_singleton_erase_deleted(tmp_path: Path) -> None:
    store = _store(tmp_path)  # no singleton row, as after an erase
    state = store.read(NOW)
    assert state.last_finished_at is None
    assert state.loose_fingerprint is None
    assert state.passes_today == 0
    # Reserve and finish also work from the erased shape.
    assert store.reserve(NOW, "fp", 2) is not None
    store.finish(NOW)
    assert store.read(NOW).last_finished_at == NOW


def test_read_refreshes_the_seed_from_a_later_tidy_finish(tmp_path: Path) -> None:
    seeded = NOW - timedelta(hours=2)
    tidy_finished = NOW - timedelta(minutes=3)  # after the migration seed
    store = _store(tmp_path, seed=seeded.isoformat())
    state = store.read(NOW, tidy_last_finished=tidy_finished)
    assert state.last_finished_at == tidy_finished
    # The refresh persists, and never moves the anchor backwards.
    assert store.read(NOW).last_finished_at == tidy_finished
    assert store.read(NOW, tidy_last_finished=seeded).last_finished_at == tidy_finished


def test_reserve_counts_to_the_cap_and_records_the_loose_set(tmp_path: Path) -> None:
    store = _store(tmp_path, seed=None)
    first = store.reserve(NOW, "fp-a", 2)
    assert first is not None
    assert store.read(NOW).passes_today == 1
    assert store.read(NOW).loose_fingerprint == "fp-a"
    # An over-budget pass with no loose lines keeps the fingerprint.
    assert store.reserve(NOW, None, 2) is not None
    assert store.read(NOW).loose_fingerprint == "fp-a"
    assert store.reserve(NOW, "fp-b", 2) is None  # cap: nothing recorded
    state = store.read(NOW)
    assert state.passes_today == 2
    assert state.loose_fingerprint == "fp-a"


def test_release_gives_back_count_and_fingerprint(tmp_path: Path) -> None:
    store = _store(tmp_path)
    reservation = store.reserve(NOW, "fp-a", 2)
    assert reservation is not None
    store.release(reservation)
    state = store.read(NOW)
    assert state.passes_today == 0
    assert state.loose_fingerprint is None


def test_finish_stamps_forward_only(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.finish(NOW)
    store.finish(NOW - timedelta(minutes=5))
    assert store.read(NOW).last_finished_at == NOW


def test_passes_count_by_the_owner_local_day(tmp_path: Path) -> None:
    store = _store(tmp_path)
    late = datetime(2026, 12, 15, 23, 30, tzinfo=timezone(timedelta(hours=14)))
    reservation = store.reserve(late, None, 2)
    assert reservation is not None
    # The day is the owner-local date of the instant (system local
    # time), not the UTC date the timestamp happens to carry.
    assert reservation.day == late.astimezone().date().isoformat()
    assert store.read(late).passes_today == 1
    assert store.read(late + timedelta(days=1)).passes_today == 0
