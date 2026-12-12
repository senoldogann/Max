"""The stored conversation taint flag (task 319).

The flag only ever goes from 0 to 1: nothing here clears it, and the
conversation keeps it across runs and engine restarts.
"""

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from maxd.store.db import connect, initialize_database


class ConversationMissingError(LookupError):
    """The conversation a run belongs to is not in the store."""


@dataclass(frozen=True, slots=True)
class ConversationTaintStore:
    """The ``conversations.tainted`` column in the engine SQLite store."""

    database_path: Path

    def is_tainted(self, conversation_id: str) -> bool:
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "tuple[int] | None",
                connection.execute(
                    "SELECT tainted FROM conversations WHERE id = ?", (conversation_id,)
                ).fetchone(),
            )
        if row is None:
            raise ConversationMissingError(conversation_id)
        return row[0] == 1

    def mark_run(self, run_id: str) -> None:
        """Taint the conversation ``run_id`` belongs to.

        A run with no stored row has no conversation to mark; its in-memory
        latch still holds for the rest of the run.
        """
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "UPDATE conversations SET tainted = 1 WHERE tainted = 0"
                " AND id = (SELECT conversation_id FROM runs WHERE id = ?)",
                (run_id,),
            )
