"""Reading and writing the scheduler-wide hold row (task 448).

A small module of its own: ``store/goals.py`` has grown past 400 lines and
the hold is two statements on one row, so it lives here and the store's
methods only supply the connection and the write stamp.
"""

import sqlite3

from maxd.schedules.hold import SchedulerHoldOut


def read_scheduler_hold(db: sqlite3.Connection) -> SchedulerHoldOut:
    """The scheduler-wide hold; no stored row yet reads as not paused."""
    row = db.execute("SELECT paused, updated_at FROM scheduler_state WHERE id = 1").fetchone()
    if row is None:
        return SchedulerHoldOut(paused=False, updated_at=None)
    data = dict(row)
    data["paused"] = bool(data["paused"])
    return SchedulerHoldOut.model_validate(data)


def write_scheduler_hold(db: sqlite3.Connection, paused: bool, updated_at: str) -> SchedulerHoldOut:
    """Store the hold, stamped at the write, and read it back."""
    row = db.execute(
        """INSERT INTO scheduler_state(id, paused, updated_at) VALUES (1, ?, ?)
           ON CONFLICT(id) DO UPDATE SET paused = excluded.paused,
               updated_at = excluded.updated_at
           RETURNING paused, updated_at""",
        (int(paused), updated_at),
    ).fetchone()
    if row is None:
        raise AssertionError("the upsert returned no row")
    data = dict(row)
    data["paused"] = bool(data["paused"])
    return SchedulerHoldOut.model_validate(data)
