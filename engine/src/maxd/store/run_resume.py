"""Resume claims for cut-off runs (task 333).

One ``run_resumes`` row per original run, ever: the primary key is the
once-only record shared by the owner's manual resume and the automatic
scheduled retry. The claim and the queued resume run commit together for a
manual resume; a scheduled retry claims first (with its due time, so a
restart inside the delay re-arms it) and creates its run when it fires.
The resumed run queues through the chat queue in the same conversation,
carrying the original provider, schedule id and approval mode, and the
note stored with the claim briefs it when it starts.
"""

import json
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from maxd.agent.resume_note import (
    CutOffSummary,
    outward_categories,
    resumable_error,
    summarize_cut_off,
)
from maxd.agent.resume_note import resume_note as build_resume_note
from maxd.json_types import JsonObject
from maxd.providers.base import Error
from maxd.providers.events import event_from_dict
from maxd.store.db import connect, initialize_database
from maxd.store.runs import Run, RunRow, run_from_row
from maxd.store.scheduled_retry_claims import OWNER_STOPPED_RETRY, release_hold_expiry_retry

_RUN_FIELDS = (
    "id, conversation_id, status, created_at, finished_at, approval_mode, provider, schedule_id,"
    " steered_into, kind"
)
#: The run is the newest in its conversation: the conversation has not
#: moved on past the cut-off, so resuming it cannot duplicate later work.
_LATEST = (
    "NOT EXISTS (SELECT 1 FROM runs later WHERE later.conversation_id = runs.conversation_id"
    " AND later.rowid > runs.rowid)"
)
#: An owner or scheduled chat, never a memory tidy or ideas private run.
_LITERAL_CHAT = (
    "EXISTS (SELECT 1 FROM conversations c WHERE c.id = runs.conversation_id"
    " AND c.title_kind = 'literal')"
)
#: Providers a resume cannot brief: a Go run sends only the message it
#: answers (task 374), and a resume run stores none of its own, so it
#: would start with no prompt and no note (review-491-r1).
_NO_RESUME_PROVIDERS = frozenset({"opencode-go"})
_UNCLAIMED = "NOT EXISTS (SELECT 1 FROM run_resumes WHERE original_run_id = runs.id)"
#: An instant run is never resumable (task 691): no replay of its step.
_NOT_INSTANT = "runs.instant = 0"
_MANUAL_AVAILABLE = (
    "NOT EXISTS (SELECT 1 FROM run_resumes WHERE original_run_id = runs.id"
    f" AND NOT ({OWNER_STOPPED_RETRY}))"
)
#: An instant run is never resumable (task 691): no replay of its step.
_NOT_INSTANT = "runs.instant = 0"


@dataclass(frozen=True, slots=True)
class CutOffRun:
    """A terminal run read for a resume decision."""

    run: Run
    error: Error | None
    summary: CutOffSummary
    #: An outward call ran: a tool call classified outward, or an allowed
    #: approval in a risky category.
    has_outward: bool
    #: The run itself is a resume of an earlier cut-off run.
    is_resume: bool
    eligible: bool
    #: An owner-stopped retry is still available manually, never automatically.
    automatic_eligible: bool

    @property
    def note(self) -> str:
        return build_resume_note(self.summary)


@dataclass(frozen=True, slots=True)
class PendingRetry:
    """A claimed scheduled retry whose run has not been created yet.

    The schedule id rides along so the retry can keep the
    one-run-per-schedule rule before its own run exists (task 723).
    """

    original_run_id: str
    conversation_id: str
    schedule_id: str
    due_at: datetime


def provider_supports_resume(provider: str) -> bool:
    """Whether runs under the configured ``provider`` may be resumed or retried."""
    return provider not in _NO_RESUME_PROVIDERS


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def load_cut_off(path: Path, run_id: str) -> CutOffRun | None:
    """Read one run with everything a resume decision needs, or ``None``."""
    initialize_database(path)
    with closing(connect(path)) as db:
        row = cast(
            "tuple[*RunRow, int, int, int, int, int, int] | None",
            db.execute(
                f"SELECT {_RUN_FIELDS}, {_LATEST}, {_LITERAL_CHAT},"
                f" {_MANUAL_AVAILABLE}, {_UNCLAIMED},"
                " EXISTS (SELECT 1 FROM run_resumes WHERE new_run_id = runs.id),"
                " runs.instant"
                " FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone(),
        )
        if row is None:
            return None
        run = run_from_row(row[:10])
        latest, literal, manual_available, unclaimed, is_resume, instant = map(bool, row[10:])
        events = [
            event_from_dict(cast(JsonObject, json.loads(data)))
            for (data,) in cast(
                "list[tuple[str]]",
                db.execute(
                    "SELECT data FROM run_events WHERE run_id = ? ORDER BY id ASC", (run_id,)
                ).fetchall(),
            )
        ]
        allowed_categories = [
            category
            for (category,) in cast(
                "list[tuple[str]]",
                db.execute(
                    "SELECT category FROM approvals WHERE run_id = ? AND status = 'allowed'",
                    (run_id,),
                ).fetchall(),
            )
        ]
    summary = summarize_cut_off(events)
    error = next((event for event in reversed(events) if isinstance(event, Error)), None)
    eligible = (
        not instant
        and run.status == "error"
        and error is not None
        and resumable_error(error.code, error.message)
        and latest
        and literal
        and manual_available
    )
    return CutOffRun(
        run=run,
        error=error,
        summary=summary,
        has_outward=summary.has_outward or outward_categories(allowed_categories),
        is_resume=is_resume,
        eligible=eligible,
        automatic_eligible=eligible and unclaimed,
    )


def resumable_context_ids(path: Path, run_ids: list[str]) -> set[str]:
    """Of ``run_ids``, those whose context allows a resume.

    The error-code half of the decision is the caller's, from the events
    or failure it already read; this answers latest-in-chat, literal chat,
    unclaimed and terminal in one query.
    """
    if not run_ids:
        return set()
    placeholders = ", ".join("?" for _ in run_ids)
    with closing(connect(path)) as db:
        rows = cast(
            "list[tuple[str]]",
            db.execute(
                f"SELECT id FROM runs WHERE id IN ({placeholders}) AND status = 'error'"
                f" AND {_LATEST} AND {_LITERAL_CHAT} AND {_MANUAL_AVAILABLE} AND {_NOT_INSTANT}",
                run_ids,
            ).fetchall(),
        )
    return {row[0] for row in rows}


def _insert_resume_run(db: sqlite3.Connection, original: Run, stamp: str) -> str:
    run_id = uuid4().hex
    db.execute(
        "INSERT INTO runs (id, conversation_id, status, created_at, approval_mode, provider,"
        " schedule_id, kind) VALUES (?, ?, 'queued', ?, ?, ?, ?, ?)",
        (
            run_id,
            original.conversation_id,
            stamp,
            original.approval_mode,
            original.provider,
            original.schedule_id,
            original.kind,
        ),
    )
    return run_id


def _original(db: sqlite3.Connection, run_id: str) -> Run | None:
    row = cast(
        "RunRow | None",
        db.execute(f"SELECT {_RUN_FIELDS} FROM runs WHERE id = ?", (run_id,)).fetchone(),
    )
    return run_from_row(row) if row is not None else None


def claim_manual_resume(path: Path, run_id: str, note: str, provider: str) -> str | None:
    """Claim ``run_id`` for a manual resume and queue its run, atomically.

    An owner-stopped automatic claim may become the explicit manual claim.
    Otherwise ``None`` when already claimed or no longer latest in its chat.
    """
    stamp = _utc_now()
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        original = _original(db, run_id)
        if original is None or original.status != "error":
            return None
        try:
            db.execute(
                "INSERT INTO run_resumes (original_run_id, kind, note, created_at)"
                f" SELECT id, 'manual', ?, ? FROM runs WHERE id = ? AND {_LATEST}"
                f" AND {_LITERAL_CHAT}"
                " ON CONFLICT(original_run_id) DO UPDATE SET kind = 'manual',"
                " note = excluded.note, created_at = excluded.created_at,"
                f" due_at = NULL, skipped = NULL WHERE {OWNER_STOPPED_RETRY}",
                (note, stamp, run_id),
            )
        except sqlite3.IntegrityError:
            return None
        if db.execute("SELECT changes()").fetchone()[0] != 1:
            return None
        if original.provider is None:
            original = Run(
                original.id,
                original.conversation_id,
                original.status,
                original.created_at,
                original.finished_at,
                original.approval_mode,
                provider,
                original.schedule_id,
            )
        new_run_id = _insert_resume_run(db, original, stamp)
        db.execute(
            "UPDATE run_resumes SET new_run_id = ? WHERE original_run_id = ?",
            (new_run_id, run_id),
        )
    return new_run_id


def claim_scheduled_retry(path: Path, run_id: str, note: str, due_at: datetime) -> bool:
    """Record the once-only scheduled retry before any timer starts."""
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        try:
            cursor = db.execute(
                "INSERT INTO run_resumes (original_run_id, kind, note, due_at, created_at)"
                f" SELECT id, 'scheduled_retry', ?, ?, ? FROM runs WHERE id = ?"
                f" AND status = 'error' AND schedule_id IS NOT NULL AND {_LATEST}"
                f" AND {_LITERAL_CHAT}",
                (note, due_at.isoformat(), _utc_now(), run_id),
            )
        except sqlite3.IntegrityError:
            return False
    return cursor.rowcount == 1


type RetryOutcome = Literal["created", "skipped", "gone"]


def create_retry_run(path: Path, original_run_id: str) -> tuple[RetryOutcome, str | None]:
    """Create a claimed retry's queued run, re-checking the chat at fire time.

    ``skipped`` when the chat moved on since the claim (a newer run, or the
    chat is no longer literal): the old task must not re-run after newer
    work, so the claim is marked spent with the reason and no run is made.
    ``gone`` when the run already exists or the claim is gone (the
    conversation was deleted meanwhile).
    """
    stamp = _utc_now()
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = cast(
            "tuple[str | None, str | None] | None",
            db.execute(
                "SELECT new_run_id, skipped FROM run_resumes WHERE original_run_id = ?",
                (original_run_id,),
            ).fetchone(),
        )
        if row is None or row[0] is not None or row[1] is not None:
            return "gone", None
        if release_hold_expiry_retry(db, original_run_id):
            return "gone", None
        original = _original(db, original_run_id)
        if original is None:
            return "gone", None
        current = db.execute(
            f"SELECT 1 FROM runs WHERE id = ? AND {_LATEST} AND {_LITERAL_CHAT}",
            (original_run_id,),
        ).fetchone()
        if current is None:
            db.execute(
                "UPDATE run_resumes SET skipped = 'chat_moved_on' WHERE original_run_id = ?",
                (original_run_id,),
            )
            return "skipped", None
        new_run_id = _insert_resume_run(db, original, stamp)
        db.execute(
            "UPDATE run_resumes SET new_run_id = ? WHERE original_run_id = ?",
            (new_run_id, original_run_id),
        )
    return "created", new_run_id


def pending_retries(path: Path) -> list[PendingRetry]:
    """Claimed scheduled retries still waiting for their run, oldest due first."""
    initialize_database(path)
    with closing(connect(path)) as db:
        rows = cast(
            "list[tuple[str, str, str, str]]",
            db.execute(
                "SELECT rr.original_run_id, r.conversation_id, r.schedule_id, rr.due_at"
                " FROM run_resumes rr"
                " JOIN runs r ON r.id = rr.original_run_id"
                " WHERE rr.kind = 'scheduled_retry' AND rr.new_run_id IS NULL"
                " AND rr.skipped IS NULL AND r.schedule_id IS NOT NULL"
                " ORDER BY rr.due_at ASC"
            ).fetchall(),
        )
    return [
        PendingRetry(run_id, conversation_id, schedule_id, datetime.fromisoformat(due_at))
        for run_id, conversation_id, schedule_id, due_at in rows
    ]


def scheduled_cut_off_candidates(path: Path, finished_since: datetime) -> list[str]:
    """Scheduled runs cut off recently enough for a startup retry scan.

    Restart recovery stamps the finish at restart, so the window only
    excludes stale failures (for example from before this feature shipped)
    that a startup must not suddenly retry.
    """
    initialize_database(path)
    with closing(connect(path)) as db:
        rows = cast(
            "list[tuple[str]]",
            db.execute(
                "SELECT id FROM runs WHERE schedule_id IS NOT NULL AND status = 'error'"
                " AND finished_at >= ?"
                f" AND {_LATEST} AND {_LITERAL_CHAT} AND {_UNCLAIMED}"
                " AND NOT EXISTS (SELECT 1 FROM run_resumes WHERE new_run_id = runs.id)"
                " ORDER BY finished_at ASC",
                (finished_since.isoformat(),),
            ).fetchall(),
        )
    return [row[0] for row in rows]


def resume_note_for(path: Path, run_id: str) -> str | None:
    """The briefing stored for the resume run ``run_id``, if it is one."""
    with closing(connect(path)) as db:
        row = cast(
            "tuple[str] | None",
            db.execute("SELECT note FROM run_resumes WHERE new_run_id = ?", (run_id,)).fetchone(),
        )
    return row[0] if row is not None else None


def resume_origins_in(db: sqlite3.Connection, conversation_id: str) -> dict[str, str]:
    """Each resume run in the conversation, mapped to the run it resumed."""
    rows = cast(
        "list[tuple[str, str]]",
        db.execute(
            "SELECT rr.new_run_id, rr.original_run_id FROM run_resumes rr"
            " JOIN runs r ON r.id = rr.new_run_id"
            " WHERE r.conversation_id = ? AND rr.new_run_id IS NOT NULL",
            (conversation_id,),
        ).fetchall(),
    )
    return dict(rows)


def resume_origins(path: Path, conversation_id: str) -> dict[str, str]:
    """Each resume run in the conversation, mapped to the run it resumed."""
    with closing(connect(path)) as db:
        return resume_origins_in(db, conversation_id)


def resume_root(origins: Mapping[str, str], run_id: str) -> str:
    """The run whose owner message ``run_id`` answers, through any chain of
    resumes; ``run_id`` itself when it is not a resume."""
    seen: set[str] = set()
    while run_id in origins and run_id not in seen:
        seen.add(run_id)
        run_id = origins[run_id]
    return run_id
