"""The agent's own schedules: its cap and its Ask Risky mode, checked where it writes.

The count and the insert share one ``BEGIN IMMEDIATE`` transaction, so two
runs creating at once cannot both take the last place under the cap. A
Full Auto spec is refused here too, whatever the chat's mode (review-524).
"""

import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from maxd.schedules.agent_rules import agent_cap_reached, agent_mode_allowed
from maxd.schedules.models import ScheduleOut, ScheduleSpec
from maxd.store.db import connect
from maxd.store.schedule_insert import insert_schedule

#: Switched on and not a one-off that already fired: a fired one-off keeps
#: its slot until it is moved, which clears the slot (``store.goals``).
_ACTIVE_AGENT_SCHEDULES = """
    SELECT COUNT(*) FROM schedules
    WHERE created_by = 'agent' AND enabled = 1
      AND NOT (kind = 'once' AND last_slot IS NOT NULL)
"""


class TooManyAgentSchedulesError(Exception):
    """The agent already has ``MAX_AGENT_SCHEDULES`` active schedules."""


class FullAutoFromAgentError(Exception):
    """The agent asked for a Full Auto schedule; only the owner sets that."""


@dataclass(frozen=True, slots=True)
class AgentScheduleRequest:
    """One schedule_create call: the spec and the run it came from."""

    spec: ScheduleSpec
    source_conversation_id: str
    #: The chat a one-off homes in; None for a scheduled run's create.
    calling_chat_id: str | None


@contextmanager
def _connection(path: Path) -> Generator[sqlite3.Connection]:
    with closing(connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


def _active(db: sqlite3.Connection) -> int:
    row = db.execute(_ACTIVE_AGENT_SCHEDULES).fetchone()
    return int(row[0]) if row is not None else 0


def _conversation_exists(db: sqlite3.Connection, conversation_id: str) -> bool:
    row = db.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    return row is not None


@dataclass(frozen=True, slots=True)
class AgentScheduleStore:
    database_path: Path

    def active_count(self) -> int:
        with _connection(self.database_path) as db:
            return _active(db)

    def create(self, request: AgentScheduleRequest, now: datetime) -> ScheduleOut:
        """Insert an agent schedule, or raise before writing anything.

        Raises ``FullAutoFromAgentError``, ``TooManyAgentSchedulesError``,
        and the insert's own ``TooManyEnabledSchedulesError`` and
        ``UnknownGoalError``.
        """
        spec = request.spec
        if not agent_mode_allowed(spec.approval_mode):
            raise FullAutoFromAgentError
        spec.require_future_run_at(now)
        with _connection(self.database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            if agent_cap_reached(_active(db)):
                raise TooManyAgentSchedulesError
            # A chat deleted mid-run leaves no source to name.
            exists = _conversation_exists(db, request.source_conversation_id)
            source = request.source_conversation_id if exists else None
            return insert_schedule(db, spec, request.calling_chat_id, "agent", source)
