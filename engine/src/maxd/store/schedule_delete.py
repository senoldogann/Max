"""Delete a schedule only at the revision the owner approved (task 768).

The agent's schedule_delete shows a card built from a snapshot. An owner
edit committed while the card waits must survive the original approval,
so the delete compares the owner-editable fields inside the same write
transaction and leaves an edited schedule in place.
"""

import sqlite3
from typing import Literal

from maxd.schedules.models import ScheduleOut, ScheduleSpec

#: What a confirmed delete did: removed it, found it gone, or found it edited.
type ConfirmedDelete = Literal["deleted", "missing", "changed"]


def owner_fields(schedule: ScheduleSpec) -> dict[str, object]:
    """The owner-editable fields, so run bookkeeping never reads as an edit."""
    return schedule.model_dump(include=set(ScheduleSpec.model_fields))


def delete_if_approved(
    db: sqlite3.Connection, current: ScheduleOut | None, approved: ScheduleOut
) -> ConfirmedDelete:
    """Delete ``current`` when it is still the ``approved`` revision.

    The caller holds BEGIN IMMEDIATE and read ``current`` inside it.
    """
    if current is None or current.id != approved.id:
        return "missing"
    if owner_fields(current) != owner_fields(approved):
        return "changed"
    db.execute("DELETE FROM schedules WHERE id=?", (current.id,))
    return "deleted"
