"""Goal parent rules kept inside the store write transaction."""

import sqlite3
from typing import cast


class GoalHasChildrenError(Exception):
    """The owner must detach or remove subgoals before deleting this goal."""


class InvalidGoalParentError(ValueError):
    """A parent does not exist or would introduce a cycle."""


def validate_parent(db: sqlite3.Connection, goal_id: str, parent_id: str | None) -> None:
    """Check under the same write lock as the insert/update."""
    if parent_id is None:
        return
    seen = {goal_id}
    cursor: str | None = parent_id
    while cursor is not None:
        if cursor in seen:
            raise InvalidGoalParentError("A goal cannot be its own ancestor.")
        seen.add(cursor)
        row = db.execute("SELECT parent_id FROM goals WHERE id=?", (cursor,)).fetchone()
        if row is None:
            raise InvalidGoalParentError("Parent goal not found.")
        cursor = cast("str | None", row["parent_id"])
