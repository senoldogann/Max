"""The approval mode that holds now for a run in progress (task 386).

A run is bound to a mode and a start rule when it is claimed. The gate
reads the mode again on every check, so a mode the owner narrows
mid-run narrows the run (``docs/permissions.md``). This module is that
read and the ordering of the two modes; ``PolicyStore`` opens the
connection and turns a store error into its own error type.
"""

import logging
import sqlite3

from maxd.schedules.models import ApprovalMode

logger = logging.getLogger(__name__)

_MODE_RANK: dict[ApprovalMode, int] = {"full_auto": 0, "ask_risky": 1}


def stricter_mode(first: ApprovalMode, second: ApprovalMode) -> ApprovalMode:
    """The stricter of two approval modes: Ask Risky beats Full Auto."""
    return first if _MODE_RANK[first] >= _MODE_RANK[second] else second


def stored_mode(value: object) -> ApprovalMode:
    """A mode column's value as a mode. A row that is gone (``None``
    from the outer join) and a value outside the two modes both count
    as Ask Risky: what cannot be read must not leave a run looser."""
    return "full_auto" if value == "full_auto" else "ask_risky"


def current_mode_in(
    connection: sqlite3.Connection, run_id: str, schedule_id: str | None
) -> ApprovalMode | None:
    """The mode that holds now for the run, or ``None`` when the run or
    its conversation is gone.

    A chat run takes its conversation's mode. A scheduled run takes the
    stricter of its conversation's mode and its schedule's, so narrowing
    either one mid-run narrows the run. The schedule is outer-joined:
    the owner can delete a schedule while its run goes on, and that run
    then counts as Ask Risky, with a warning in the log so the cards it
    starts to show can be explained. Falling back to the mode the run
    started with would undo a narrowing the owner made during the run.

    Raises ``sqlite3.Error``."""
    if schedule_id is None:
        row = connection.execute(
            "SELECT c.approval_mode FROM runs r"
            " JOIN conversations c ON c.id = r.conversation_id WHERE r.id = ?",
            (run_id,),
        ).fetchone()
        return None if row is None else stored_mode(row[0])
    row = connection.execute(
        "SELECT c.approval_mode, s.approval_mode FROM runs r"
        " JOIN conversations c ON c.id = r.conversation_id"
        " LEFT JOIN schedules s ON s.id = r.schedule_id AND s.id = ?"
        " WHERE r.id = ?",
        (schedule_id, run_id),
    ).fetchone()
    if row is None:
        return None
    if row[1] is None:
        logger.warning(
            "schedule_missing_mid_run", extra={"run_id": run_id, "schedule_id": schedule_id}
        )
    return stricter_mode(stored_mode(row[0]), stored_mode(row[1]))
