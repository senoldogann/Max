"""Spend automatic retry claims without taking away explicit manual Resume."""

from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import TypeGuard, cast

from maxd.store.db import connect
from maxd.store.run_resume import CutOffRun, load_cut_off, provider_supports_resume


def automatic_retry_candidate(cut_off: CutOffRun | None, provider: str) -> TypeGuard[CutOffRun]:
    """The same eligibility applies to a timer claim and to an owner stop."""
    return (
        cut_off is not None
        and cut_off.automatic_eligible
        and cut_off.error is not None
        and cut_off.error.code != "owner_hold_expired"
        and not cut_off.is_resume
        and not cut_off.has_outward
        and cut_off.run.schedule_id is not None
        and cut_off.run.provider == provider
        and provider_supports_resume(provider)
    )


def stop_scheduled_retries(
    path: Path, snapshot_run_ids: tuple[str, ...], provider: str, stopped_at: datetime
) -> tuple[str, ...]:
    """Spend every pending automatic retry and any eligible joined snapshot run.

    Read the terminal evidence before taking the write lock. In the short write
    transaction a concurrent claim, manual resume, or deleted run cannot be
    replaced by a new tombstone. No timers change before this commit succeeds.
    """
    eligible = [
        run_id
        for run_id in snapshot_run_ids
        if automatic_retry_candidate(load_cut_off(path, run_id), provider)
    ]
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        cancelled = cast(
            "list[tuple[str]]",
            db.execute(
                "UPDATE run_resumes SET skipped = 'owner_stopped'"
                " WHERE kind = 'scheduled_retry' AND new_run_id IS NULL AND skipped IS NULL"
                " RETURNING original_run_id"
            ).fetchall(),
        )
        for run_id in eligible:
            inserted = cast(
                "tuple[str] | None",
                db.execute(
                    "INSERT INTO run_resumes (original_run_id, kind, note, created_at, skipped)"
                    " SELECT id, 'scheduled_retry', '', ?, 'owner_stopped' FROM runs"
                    " WHERE id = ? AND status = 'error'"
                    " ON CONFLICT(original_run_id) DO NOTHING RETURNING original_run_id",
                    (stopped_at.isoformat(), run_id),
                ).fetchone(),
            )
            if inserted is not None:
                cancelled.append(inserted)
    return tuple(run_id for (run_id,) in cancelled)
