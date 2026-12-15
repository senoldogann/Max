"""Memory review slice 1 tables (task 546): persisted state and daily cap.

Dormant: the migration adds ``memory_review_state`` seeded with the
last tidy finish, so the cooldown survives the later switch to the
keyed review, and ``memory_review_days`` for the daily cap across
restarts. No trigger reads them yet and the tidy still runs; the
launcher entry joins with the reflection slot it shares.
"""

import sqlite3
from pathlib import Path

import pytest

from maxd.store import connect, db, migrations


def test_migration_seeds_state_with_the_last_tidy_finish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with sqlite3.connect(":memory:") as connection:
        with monkeypatch.context() as earlier:
            # Task 546's migration is keyed: a store from before it has
            # every numbered migration and none of the keyed ones after it.
            # Located by name, so another migration landing before it
            # does not shift the slice.
            earlier.setattr(
                migrations,
                "KEYED",
                tuple(m for m in migrations.KEYED if "memory_review_state" not in m.id),
            )
            db.migrate(connection)
        connection.execute(
            "INSERT INTO conversations (id, title, created_at, kind, title_kind)"
            " VALUES ('tidy', NULL, 't0', 'engine', 'memory_tidy')"
        )
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('chat', NULL, 't0')"
        )
        for run_id, conv, finished, schedule in (
            ("old-tidy", "tidy", "t2", None),
            ("last-tidy", "tidy", "t5", None),
            ("running-tidy", "tidy", None, None),
            # A scheduled run in the tidy conversation is not a tidy
            # finish (the latest_tidy_finish match), nor is a chat run.
            ("sched", "tidy", "t9", "schedule-1"),
            ("chat-run", "chat", "t8", None),
        ):
            connection.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at,"
                " finished_at, schedule_id) VALUES (?, ?, 'done', 't1', ?, ?)",
                (run_id, conv, finished, schedule),
            )
        connection.commit()
        db.migrate(connection)
        assert connection.execute("PRAGMA user_version").fetchone() == (migrations.known_count(),)
        assert connection.execute(
            "SELECT id, last_finished_at, loose_fingerprint FROM memory_review_state"
        ).fetchall() == [(1, "t5", None)]
        assert connection.execute("SELECT COUNT(*) FROM memory_review_days").fetchone() == (0,)
        # The state is a singleton by construction.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO memory_review_state (id) VALUES (2)")


def test_migration_seeds_no_cooldown_without_tidy_history() -> None:
    with sqlite3.connect(":memory:") as connection:
        db.migrate(connection)
        assert connection.execute(
            "SELECT last_finished_at, loose_fingerprint FROM memory_review_state"
        ).fetchall() == [(None, None)]


def test_daily_count_persists_across_reopen(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    reserve = (
        "INSERT INTO memory_review_days (day, passes, updated_at) VALUES (?, 1, ?)"
        " ON CONFLICT(day) DO UPDATE SET passes = passes + 1, updated_at = excluded.updated_at"
    )
    with connect(path) as connection:
        db.migrate(connection)
        connection.execute(reserve, ("2026-12-15", "t1"))
        connection.execute(reserve, ("2026-12-15", "t2"))
        connection.execute(reserve, ("2026-12-16", "t3"))
        connection.commit()
    with connect(path) as connection:
        rows = connection.execute(
            "SELECT day, passes FROM memory_review_days ORDER BY day"
        ).fetchall()
        assert rows == [("2026-12-15", 2), ("2026-12-16", 1)]
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO memory_review_days (day, passes, updated_at)"
                " VALUES ('2026-12-17', -1, 't4')"
            )
