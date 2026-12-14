"""The stored history summary of a conversation (task 338).

When a chat's history passes its budget, its older turns fold into a
summary (see :mod:`maxd.agent.history`) stored on the conversation row
with the id of the last message it covers. These two functions are the
whole store surface: read the pair when a run builds its history, write
it back when that build folded new turns.
"""

from contextlib import closing
from pathlib import Path
from typing import cast

from maxd.store.db import connect, initialize_database


def read_history_summary(
    database_path: Path, conversation_id: str
) -> tuple[str | None, str | None]:
    """The conversation's stored summary and its watermark message id."""
    initialize_database(database_path)
    with closing(connect(database_path)) as db:
        row = cast(
            "tuple[str | None, str | None] | None",
            db.execute(
                "SELECT history_summary, history_summary_through FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone(),
        )
    return row if row is not None else (None, None)


def store_history_summary(
    database_path: Path, conversation_id: str, summary: str | None, through: str | None
) -> None:
    """Replace the conversation's stored summary and watermark."""
    initialize_database(database_path)
    with closing(connect(database_path)) as db, db:
        db.execute(
            "UPDATE conversations SET history_summary = ?, history_summary_through = ?"
            " WHERE id = ?",
            (summary, through, conversation_id),
        )
