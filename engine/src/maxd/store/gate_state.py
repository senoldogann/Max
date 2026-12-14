"""The approval gate's per-step read: policy and run state in one snapshot.

The gate re-reads both before every step of a multi-step act, so the
read is one connection: the run's state, its current mode (task 386)
and the policy row come from the same snapshot, and a locked database
costs one busy timeout, not one per table. Callers on the event loop
run this in a thread; a locked database must never hold the loop
(task 397).
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from maxd.schedules.models import ApprovalMode
from maxd.store.db import connect, initialize_database
from maxd.store.policy import CATEGORIES, Policy, PolicyCorruptError, policy_from_row
from maxd.store.run_mode import current_mode_in

# Column names are fixed here, never built from request input. The LEFT
# JOIN keeps one row when the policy row is missing, so the run state
# still reads and the policy reports corrupt.
_SELECT = (
    "SELECT EXISTS(SELECT 1 FROM runs WHERE id = ? AND status = 'running'),"
    " p.revision, "
    + ", ".join(f'p."{category}"' for category in CATEGORIES)
    + " FROM (SELECT 1) AS one LEFT JOIN permission_policy AS p ON p.id = 1"
)


@dataclass(frozen=True, slots=True)
class GateState:
    """One snapshot for a gate decision.

    ``policy`` is ``None`` when the policy row is unreadable; the gate
    fails closed on it, exactly as it did on ``PolicyCorruptError``.
    """

    policy: Policy | None
    running: bool
    #: The mode that holds now for the run (task 386); ``None`` when the
    #: run or its conversation is gone, so the gate keeps the start mode.
    current_mode: ApprovalMode | None = None


def read_gate_state(database_path: Path, run_id: str, schedule_id: str | None = None) -> GateState:
    """Read the policy and whether ``run_id`` is running, on one connection.

    A database that cannot be read at all (locked past the busy
    timeout, corrupt) fails closed both ways: no policy, not running.
    The gate then refuses with its usual texts instead of raising out
    of a step that was about to act.
    """
    initialize_database(database_path)
    try:
        with closing(connect(database_path)) as connection:
            row = cast(
                "tuple[object, ...] | None",
                connection.execute(_SELECT, (run_id,)).fetchone(),
            )
            try:
                current_mode = current_mode_in(connection, run_id, schedule_id)
            except sqlite3.Error:
                # The run state read, but its current mode did not: the
                # policy counts as unreadable, so the gate fails closed
                # with that reason instead of calling the run ended.
                current_mode = None
                mode_unreadable = True
            else:
                mode_unreadable = False
    except sqlite3.Error:
        return GateState(None, False)
    if row is None:  # The LEFT JOIN always yields one row; fail closed anyway.
        return GateState(None, False)
    try:
        policy: Policy | None = policy_from_row(row[1:])
    except PolicyCorruptError:
        policy = None
    if mode_unreadable:
        policy = None
    return GateState(policy, bool(row[0]), current_mode)
