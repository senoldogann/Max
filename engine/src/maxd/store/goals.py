"""Transactional goal and schedule persistence in the existing SQLite store."""

import logging
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from maxd.schedules.due import slot_after_patch
from maxd.schedules.models import (
    GoalOut,
    GoalPatch,
    GoalSpec,
    ScheduleClaudeChoice,
    ScheduleOut,
    SchedulePatch,
    SchedulerHoldOut,
    ScheduleSpec,
    schedule_create_proof_target,
)
from maxd.schedules.rules import MAX_CONSECUTIVE_SCHEDULE_FAILURES, MAX_ENABLED_SCHEDULES
from maxd.store.db import connect
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof
from maxd.store.goal_tree import GoalHasChildrenError, validate_parent
from maxd.store.schedule_home import home_for_new_schedule
from maxd.store.schedule_proof import prove_patch

_LOG = logging.getLogger(__name__)
#: Schedule ids already logged as invalid, so a bad row logs once per process.
_INVALID_LOGGED: set[str] = set()


class GoalInUseError(Exception):
    """The owner must unlink or remove schedules before deleting this goal."""


class UnknownGoalError(Exception):
    """A schedule referenced a goal that does not exist."""


class UnsupportedScheduleModelError(Exception):
    """This schedule uses a different provider."""


class TooManyEnabledSchedulesError(Exception):
    """The owner already has the maximum schedules switched on."""


def _goal(row: sqlite3.Row | None) -> GoalOut | None:
    return GoalOut.model_validate(dict(row)) if row is not None else None


def schedule_from_row(row: sqlite3.Row | None) -> ScheduleOut | None:
    if row is None:
        return None
    data = dict(row)
    data["needs_desktop"] = bool(data["needs_desktop"])
    data["enabled"] = bool(data["enabled"])
    return ScheduleOut.model_validate(data)


def _valid_schedule(row: sqlite3.Row | None) -> ScheduleOut | None:
    """One stored schedule, or None when the row no longer validates.

    A row written by an older build (bad cron, timezone or provider) is
    skipped and logged once per schedule id instead of failing every read:
    the scheduler keeps firing the rest and the list endpoint leaves the
    row out rather than answering 500.
    """
    try:
        return schedule_from_row(row)
    except Exception as error:
        schedule_id = str(row["id"]) if row is not None else ""
        if schedule_id not in _INVALID_LOGGED:
            _INVALID_LOGGED.add(schedule_id)
            _LOG.error(
                "schedule_row_invalid",
                extra={"schedule_id": schedule_id, "error_type": type(error).__name__},
            )
        return None


def _required[T](value: T | None) -> T:
    assert value is not None  # successful INSERT or UPDATE RETURNING
    return value


def _now() -> str:
    return datetime.now(UTC).isoformat()


@contextmanager
def _connection(path: Path) -> Generator[sqlite3.Connection]:
    with closing(connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


@dataclass(frozen=True, slots=True)
class GoalStore:
    database_path: Path

    def list(self) -> list[GoalOut]:
        with _connection(self.database_path) as db:
            rows = db.execute("SELECT * FROM goals ORDER BY created_at DESC, id DESC")
            return [_required(_goal(row)) for row in rows]

    def get(self, goal_id: str) -> GoalOut | None:
        with _connection(self.database_path) as db:
            return _goal(db.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone())

    def create(self, spec: GoalSpec) -> GoalOut:
        goal_id = uuid4().hex
        parent_id = spec.parent_id
        args = spec.model_dump(mode="json") | {"id": goal_id, "created_at": _now()}
        with _connection(self.database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            validate_parent(db, goal_id, parent_id)
            row = db.execute(
                """INSERT INTO goals(
                       id, title, category, status, progress_note, created_at, parent_id
                   )
                   VALUES (:id, :title, :category, :status, :progress_note, :created_at, :parent_id)
                   RETURNING *""",
                args,
            ).fetchone()
            return _required(_goal(row))

    def patch(self, goal_id: str, patch: GoalPatch) -> GoalOut | None:
        with _connection(self.database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            prior = _goal(db.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone())
            if prior is None:
                return None
            before = prior.model_dump(include=set(GoalSpec.model_fields))
            spec = GoalSpec.model_validate(before | patch.model_dump(exclude_unset=True))
            if "parent_id" in patch.model_fields_set:
                validate_parent(db, goal_id, spec.parent_id)
            previous = prior.status if prior.status != "done" else prior.previous_status
            args = spec.model_dump(mode="json") | {
                "id": goal_id,
                "previous": previous if spec.status == "done" else None,
            }
            return _goal(
                db.execute(
                    """UPDATE goals SET title=:title, category=:category,
                   status=:status, progress_note=:progress_note, parent_id=:parent_id,
                   previous_status=:previous WHERE id=:id RETURNING *""",
                    args,
                ).fetchone()
            )

    def set_progress(self, goal_id: str, note: str) -> bool:
        with _connection(self.database_path) as db:
            return (
                db.execute("UPDATE goals SET progress_note=? WHERE id=?", (note, goal_id)).rowcount
                == 1
            )

    def delete(self, goal_id: str) -> bool:
        with _connection(self.database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM goals WHERE parent_id=? LIMIT 1", (goal_id,)).fetchone():
                raise GoalHasChildrenError
            try:
                return db.execute("DELETE FROM goals WHERE id=?", (goal_id,)).rowcount == 1
            except sqlite3.IntegrityError as error:
                # A RESTRICT foreign key is implemented as a trigger in SQLite.
                if error.sqlite_errorname not in {
                    "SQLITE_CONSTRAINT_FOREIGNKEY",
                    "SQLITE_CONSTRAINT_TRIGGER",
                }:
                    raise
                raise GoalInUseError from None


def _require_enabled_room(db: sqlite3.Connection) -> None:
    """Refuse one more enabled schedule past the cap.

    The caller holds ``BEGIN IMMEDIATE``, so the count and the write
    it guards cannot race another create or switch-on.
    """
    row = db.execute("SELECT COUNT(*) FROM schedules WHERE enabled = 1").fetchone()
    if row is not None and int(row[0]) >= MAX_ENABLED_SCHEDULES:
        raise TooManyEnabledSchedulesError


def _apply_patch(
    db: sqlite3.Connection,
    schedule_id: str,
    patch: SchedulePatch,
    prior: ScheduleOut,
    spec: ScheduleSpec,
    now: datetime,
) -> ScheduleOut | None:
    """Write one merged spec back over the stored row."""
    # Only a patch that sets run_at or kind=once revalidates the time,
    # so pausing an old one-off still works.
    rescheduled = "run_at" in patch.model_fields_set or patch.kind == "once"
    if rescheduled:
        spec.require_future_run_at(now)
    # A one-off moved to a new time (or a schedule turned into one)
    # must fire there even if an earlier slot already ran, so clear
    # last_slot in the same UPDATE. Other patches to a one-off keep it,
    # so pausing or editing a spent one-off never resurrects it.
    clear_slot = rescheduled and spec.kind == "once"
    # A cron switched on or retimed moves last_slot up to now, so the
    # slots that already passed never run; any other cron patch keeps it.
    kept_slot = slot_after_patch(prior, spec, now)
    # Switching a schedule on is the one patch the enabled cap and the
    # failure counter both care about: it needs a free slot among the
    # enabled schedules, and it starts the counter again from zero.
    switching_on = spec.enabled and not prior.enabled
    if switching_on:
        _require_enabled_room(db)
    args = spec.model_dump(mode="json") | {
        "id": schedule_id,
        "clear_slot": clear_slot,
        "kept_slot": kept_slot.isoformat() if kept_slot is not None else None,
        "reset_failures": switching_on,
    }
    try:
        row = db.execute(
            """UPDATE schedules SET goal_id=:goal_id, prompt=:prompt, kind=:kind,
               cron=:cron, run_at=:run_at, timezone=:timezone, needs_desktop=:needs_desktop,
               approval_mode=:approval_mode, provider=:provider, enabled=:enabled,
               model=:model, effort=:effort,
               last_slot=CASE WHEN :clear_slot THEN NULL ELSE :kept_slot END,
               consecutive_failures=CASE WHEN :reset_failures THEN 0
                   ELSE consecutive_failures END
               WHERE id=:id RETURNING *""",
            args,
        ).fetchone()
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorname != "SQLITE_CONSTRAINT_FOREIGNKEY":
            raise
        raise UnknownGoalError from None
    return schedule_from_row(row)


def _insert_schedule(
    db: sqlite3.Connection, spec: ScheduleSpec, calling_chat_id: str | None
) -> ScheduleOut:
    """Insert one validated schedule and its home chat; the proof never reaches the row.

    The caller holds ``BEGIN IMMEDIATE``, so the enabled cap cannot race
    and the home chat commits with the schedule, even one that starts
    switched off, so it is there when the owner switches it on.
    """
    if spec.enabled:
        _require_enabled_room(db)
    created_at = _now()
    home_id = home_for_new_schedule(
        db, spec.kind, spec.prompt, spec.approval_mode, calling_chat_id, created_at
    )
    args = spec.model_dump(mode="json", exclude={"proof"}) | {
        "id": uuid4().hex,
        "created_at": created_at,
        "conversation_id": home_id,
    }
    try:
        row = db.execute(
            """INSERT INTO schedules (
                id, goal_id, prompt, kind, cron, run_at, timezone, needs_desktop,
                approval_mode, provider, enabled, model, effort, created_at,
                conversation_id
            ) VALUES (
                :id, :goal_id, :prompt, :kind, :cron, :run_at, :timezone, :needs_desktop,
                :approval_mode, :provider, :enabled, :model, :effort, :created_at,
                :conversation_id
            ) RETURNING *""",
            args,
        ).fetchone()
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorname != "SQLITE_CONSTRAINT_FOREIGNKEY":
            raise
        raise UnknownGoalError from None
    return _required(schedule_from_row(row))


@dataclass(frozen=True, slots=True)
class ScheduleStore:
    database_path: Path

    def list(self, goal_id: str | None) -> list[ScheduleOut]:
        with _connection(self.database_path) as db:
            if goal_id is None:
                rows = db.execute("SELECT * FROM schedules ORDER BY created_at DESC, id DESC")
            else:
                rows = db.execute(
                    "SELECT * FROM schedules WHERE goal_id=? ORDER BY created_at DESC, id DESC",
                    (goal_id,),
                )
            return [schedule for row in rows if (schedule := _valid_schedule(row)) is not None]

    def get(self, schedule_id: str) -> ScheduleOut | None:
        with _connection(self.database_path) as db:
            row = db.execute("SELECT * FROM schedules WHERE id=?", (schedule_id,)).fetchone()
            return _valid_schedule(row)

    def create(self, spec: ScheduleSpec, now: datetime) -> ScheduleOut:
        """Create from inside the engine, where no device bearer is involved.

        The device route uses ``create_with_proof``: a bearer alone
        must not create a Full Auto schedule (task 215). No owner chat
        called this (Settings, an idea, an engine job), so the
        schedule gets a dedicated home chat.
        """
        spec.require_future_run_at(now)
        with _connection(self.database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            return _insert_schedule(db, spec, None)

    def create_from_chat(
        self, spec: ScheduleSpec, now: datetime, calling_chat_id: str | None
    ) -> ScheduleOut:
        """Create for a run in ``calling_chat_id`` (the schedule_create tool).

        A one-off an owner run creates homes in that chat; the caller
        passes None for a scheduled run, and a non-owner calling chat
        (an engine job's) never becomes a home. See ``schedules.home``.
        """
        spec.require_future_run_at(now)
        with _connection(self.database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            return _insert_schedule(db, spec, calling_chat_id)

    def create_with_proof(
        self, spec: ScheduleSpec, proof: DeviceProof | None, now: datetime
    ) -> ScheduleOut:
        """Create a schedule for a device, proving a Full Auto one.

        A schedule born in ``full_auto`` loosens from the Ask Risky
        default (``docs/device-proof.md`` section 4), so it needs a
        valid proof over ``schedule_create_proof_target`` of the
        validated spec; without one nothing is written and
        ``DeviceProofError`` is raised. The challenge consumption and
        the insert share one BEGIN IMMEDIATE transaction. A proof on an
        Ask Risky create is ignored, never consumed.
        """
        spec.require_future_run_at(now)
        with _connection(self.database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            if spec.approval_mode == "full_auto":
                if proof is None:
                    raise DeviceProofError("creating full_auto needs device proof")
                verify_and_consume_proof(
                    db,
                    proof,
                    schedule_create_proof_target(
                        spec.prompt, spec.cron, spec.timezone, spec.approval_mode
                    ),
                    "none",
                    "full_auto",
                    "none",
                    "schedule_create",
                )
            return _insert_schedule(db, spec, None)

    def patch(self, schedule_id: str, patch: SchedulePatch, now: datetime) -> ScheduleOut | None:
        """Apply a schedule patch; a loosening needs the proof method.

        A loosening is refused here, not only in the API layer, so no
        caller can widen the mode without the device proof
        ``patch_with_proof`` carries.
        """
        return self.patch_with_proof(schedule_id, patch, None, now)

    def patch_with_proof(
        self,
        schedule_id: str,
        patch: SchedulePatch,
        proof: DeviceProof | None,
        now: datetime,
    ) -> ScheduleOut | None:
        """Apply a schedule patch, proving a Full Auto loosening or edit.

        Which proof a patch needs is ``store/schedule_proof.py``; the
        check, the challenge consumption and the write share one
        BEGIN IMMEDIATE transaction, so any failure writes nothing.
        """
        with _connection(self.database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM schedules WHERE id=?", (schedule_id,)).fetchone()
            prior = _valid_schedule(row)
            if prior is None:
                return None
            spec = prove_patch(db, schedule_id, prior, patch, proof)
            return _apply_patch(db, schedule_id, patch, prior, spec, now)

    def set_claude_choice(
        self, schedule_id: str, choice: ScheduleClaudeChoice
    ) -> ScheduleOut | None:
        """Pin a Claude choice without changing the schedule, slot or approval mode."""
        with _connection(self.database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM schedules WHERE id=?", (schedule_id,)).fetchone()
            schedule = _valid_schedule(row)
            if schedule is None:
                return None
            if schedule.provider not in ("claude-subscription", "claude-api"):
                raise UnsupportedScheduleModelError
            row = db.execute(
                "UPDATE schedules SET model=?, effort=? WHERE id=? RETURNING *",
                (choice.model, choice.effort, schedule_id),
            ).fetchone()
            return schedule_from_row(row)

    def delete(self, schedule_id: str) -> bool:
        with _connection(self.database_path) as db:
            return db.execute("DELETE FROM schedules WHERE id=?", (schedule_id,)).rowcount == 1

    def scheduler_hold(self) -> SchedulerHoldOut:
        """The scheduler-wide hold; no stored row yet reads as not paused."""
        with _connection(self.database_path) as db:
            row = db.execute(
                "SELECT paused, updated_at FROM scheduler_state WHERE id = 1"
            ).fetchone()
            if row is None:
                return SchedulerHoldOut(paused=False, updated_at=None)
            data = dict(row)
            data["paused"] = bool(data["paused"])
            return SchedulerHoldOut.model_validate(data)

    def set_scheduler_hold(self, paused: bool) -> SchedulerHoldOut:
        """Store the hold and read it back, stamped at the write."""
        with _connection(self.database_path) as db:
            row = db.execute(
                """INSERT INTO scheduler_state(id, paused, updated_at) VALUES (1, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET paused = excluded.paused,
                       updated_at = excluded.updated_at
                   RETURNING paused, updated_at""",
                (int(paused), _now()),
            ).fetchone()
            data = dict(_required(row))
            data["paused"] = bool(data["paused"])
            return SchedulerHoldOut.model_validate(data)

    def record_success(self, schedule_id: str) -> None:
        """A scheduled run finished: its failure streak is over."""
        with _connection(self.database_path) as db:
            db.execute(
                "UPDATE schedules SET consecutive_failures = 0 WHERE id = ?",
                (schedule_id,),
            )

    def record_failure(self, schedule_id: str) -> int | None:
        """Count one more failure in a row; return the new streak.

        At the limit the schedule switches itself off in the same
        update, so it cannot fire again before anyone reads the
        final push. None when the schedule is gone.
        """
        with _connection(self.database_path) as db:
            row = db.execute(
                """UPDATE schedules
                   SET consecutive_failures = consecutive_failures + 1,
                       enabled = CASE
                           WHEN consecutive_failures + 1 >= ? THEN 0 ELSE enabled END
                   WHERE id = ?
                   RETURNING consecutive_failures""",
                (MAX_CONSECUTIVE_SCHEDULE_FAILURES, schedule_id),
            ).fetchone()
            return int(row[0]) if row is not None else None
