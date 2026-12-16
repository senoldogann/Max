"""Inserting one schedule row, shared by the owner's and the agent's creates.

Every caller holds ``BEGIN IMMEDIATE``: the enabled cap, the agent's cap
and the insert they guard cannot race another create or switch-on.
"""

import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

from maxd.schedules.models import ScheduleCreator, ScheduleOut, ScheduleSpec
from maxd.schedules.rules import MAX_ENABLED_SCHEDULES
from maxd.store.schedule_home import home_for_new_schedule


class UnknownGoalError(Exception):
    """A schedule referenced a goal that does not exist."""


class TooManyEnabledSchedulesError(Exception):
    """The owner already has the maximum schedules switched on."""


class ScheduleIntentTakenError(Exception):
    """A create reused another create's intent id with a different spec."""


def schedule_from_row(row: sqlite3.Row | None) -> ScheduleOut | None:
    if row is None:
        return None
    data = dict(row)
    data["needs_desktop"] = bool(data["needs_desktop"])
    data["enabled"] = bool(data["enabled"])
    return ScheduleOut.model_validate(data)


def required[T](value: T | None) -> T:
    assert value is not None  # successful INSERT or UPDATE RETURNING
    return value


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


#: Switched on and not a one-off that already fired. A fired one-off can
#: never fire again, so it holds no place under either cap until it is
#: moved, which clears its slot (``store.goals``; task 734).
ACTIVE_SCHEDULE = "enabled = 1 AND NOT (kind = 'once' AND last_slot IS NOT NULL)"


def require_enabled_room(db: sqlite3.Connection) -> None:
    """Refuse one more active schedule past the cap, inside the caller's transaction."""
    row = db.execute(f"SELECT COUNT(*) FROM schedules WHERE {ACTIVE_SCHEDULE}").fetchone()
    if row is not None and int(row[0]) >= MAX_ENABLED_SCHEDULES:
        raise TooManyEnabledSchedulesError


def created_by_intent(
    db: sqlite3.Connection, schedule_id: str, spec: ScheduleSpec
) -> ScheduleOut | None:
    """The schedule an earlier create with this intent id made, if any (task 761).

    A lost response's retry gets that schedule instead of a second
    one, its home chat and its run. ``enabled`` is left out of the
    match: the scheduler switches a one-off off once it has run.
    """
    row = db.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    existing = schedule_from_row(row)
    if existing is None:
        return None
    stored = ScheduleSpec.model_validate(
        existing.model_dump(include=set(ScheduleSpec.model_fields))
    )
    if stored.model_copy(update={"enabled": spec.enabled}) != spec:
        raise ScheduleIntentTakenError
    return existing


def insert_schedule(
    db: sqlite3.Connection,
    spec: ScheduleSpec,
    calling_chat_id: str | None,
    created_by: ScheduleCreator = "owner",
    source_conversation_id: str | None = None,
    schedule_id: str | None = None,
) -> ScheduleOut:
    """Insert one validated schedule and its home chat; the proof never reaches the row.

    The home chat commits with the schedule, even one that starts
    switched off, so it is there when the owner switches it on.
    ``schedule_id`` is the client's intent id when it sent one.
    """
    if spec.enabled:
        require_enabled_room(db)
    created_at = now_iso()
    home_id = home_for_new_schedule(
        db, spec.kind, spec.prompt, spec.approval_mode, calling_chat_id, created_at
    )
    args = spec.model_dump(mode="json", exclude={"proof"}) | {
        "id": uuid4().hex if schedule_id is None else schedule_id,
        "created_at": created_at,
        "conversation_id": home_id,
        "created_by": created_by,
        "source_conversation_id": source_conversation_id,
    }
    try:
        row = db.execute(
            """INSERT INTO schedules (
                id, goal_id, prompt, kind, cron, run_at, timezone, needs_desktop,
                approval_mode, provider, enabled, model, effort, created_at,
                conversation_id, created_by, source_conversation_id
            ) VALUES (
                :id, :goal_id, :prompt, :kind, :cron, :run_at, :timezone, :needs_desktop,
                :approval_mode, :provider, :enabled, :model, :effort, :created_at,
                :conversation_id, :created_by, :source_conversation_id
            ) RETURNING *""",
            args,
        ).fetchone()
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorname != "SQLITE_CONSTRAINT_FOREIGNKEY":
            raise
        raise UnknownGoalError from None
    return required(schedule_from_row(row))
