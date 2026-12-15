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


class RunMissingError(LookupError):
    """The run whose conversation should be tainted is not in the store.

    Marking must not fail silently here: an unrecorded taint would let a
    later run on the same conversation start untainted, so the caller
    withholds the untrusted result instead.
    """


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

        Raises ``RunMissingError`` when the run has no stored row, rather
        than returning as if the flag were stored.
        """
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            row = cast(
                "tuple[str, int] | None",
                connection.execute(
                    "SELECT c.id, c.tainted FROM runs r"
                    " JOIN conversations c ON c.id = r.conversation_id"
                    " WHERE r.id = ?",
                    (run_id,),
                ).fetchone(),
            )
            if row is None:
                raise RunMissingError(run_id)
            if row[1] == 1:
                return
            connection.execute("UPDATE conversations SET tainted = 1 WHERE id = ?", (row[0],))
