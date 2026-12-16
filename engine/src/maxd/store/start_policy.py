"""Task 386: bind a run's category policy inside its RUNNING transaction."""

import sqlite3
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, cast

from maxd.schedules.models import ApprovalMode
from maxd.store.policy import CATEGORIES, Policy, PolicyCorruptError, policy_from_row

if TYPE_CHECKING:
    from maxd.store.runs import Run


@dataclass(frozen=True, slots=True)
class StartPolicy:
    """Immutable origin, not permission to act. Never reconstructed from a run id."""

    mode: ApprovalMode
    conversation_mode: ApprovalMode
    schedule_mode: ApprovalMode | None
    policy: Policy


# A bounded read: all category choices, no site list or grant history.
_SELECT = (
    "SELECT c.approval_mode, s.approval_mode, p.revision, "
    + ", ".join(f'p."{category}"' for category in CATEGORIES)
    + ", p.never_ask FROM permission_policy p JOIN conversations c ON c.id = ?"
    " LEFT JOIN schedules s ON s.id = ? WHERE p.id = 1"
)


def bind_start_policy(db: sqlite3.Connection, run: "Run") -> "Run":
    """The admission write owns this snapshot. No origin means no tool lease."""
    if run.status != "running":
        return run
    if not db.in_transaction or run.start_policy is not None:
        raise ValueError("a start policy requires a new admission in a transaction")
    row = cast(
        "tuple[object, ...] | None",
        db.execute(_SELECT, (run.conversation_id, run.schedule_id)).fetchone(),
    )
    if row is None or run.approval_mode not in ("full_auto", "ask_risky"):
        return run
    try:
        policy = policy_from_row(row[2:])
    except PolicyCorruptError:
        return run
    if row[0] not in ("full_auto", "ask_risky"):
        return run
    # A missing or unreadable schedule must never imply Full Auto.
    schedule: ApprovalMode | None = None
    if run.schedule_id is not None:
        schedule = "full_auto" if row[1] == "full_auto" else "ask_risky"
    origin = StartPolicy(run.approval_mode, row[0], schedule, policy)
    return replace(run, start_policy=origin)
