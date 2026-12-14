"""The agent's own schedules: its cap and its mode ceiling, checked where it writes.

The count, the conversation's current mode and the insert share one
``BEGIN IMMEDIATE`` transaction, so two runs creating at once cannot both
take the last place under the cap, and a mode the owner lowered a moment
ago is the one that bounds the new schedule.
"""

import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from maxd.schedules.agent_rules import agent_cap_reached, mode_ceiling, within_ceiling
from maxd.schedules.models import ApprovalMode, ScheduleOut, ScheduleSpec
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


class ModeAboveCeilingError(Exception):
    """The requested approval mode is freer than the conversation's."""

    def __init__(self, ceiling: ApprovalMode) -> None:
        super().__init__(ceiling)
        self.ceiling: ApprovalMode = ceiling


@dataclass(frozen=True, slots=True)
class AgentScheduleRequest:
    """One schedule_create call: the spec and the run it came from."""

    spec: ScheduleSpec
    run_mode: ApprovalMode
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


def _conversation_mode(db: sqlite3.Connection, conversation_id: str) -> ApprovalMode | None:
    row = db.execute(
        "SELECT approval_mode FROM conversations WHERE id = ?", (conversation_id,)
    ).fetchone()
    if row is None:
        return None
    mode = str(row[0])
    # An unreadable stored mode bounds as the least free one.
    return "full_auto" if mode == "full_auto" else "ask_risky"


@dataclass(frozen=True, slots=True)
class AgentScheduleStore:
    database_path: Path

    def active_count(self) -> int:
        with _connection(self.database_path) as db:
            return _active(db)

    def create(self, request: AgentScheduleRequest, now: datetime) -> ScheduleOut:
        """Insert an agent schedule, or raise before writing anything.

        Raises ``ModeAboveCeilingError``, ``TooManyAgentSchedulesError``,
        and the insert's own ``TooManyEnabledSchedulesError`` and
        ``UnknownGoalError``.
        """
        spec = request.spec
        spec.require_future_run_at(now)
        with _connection(self.database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            stored = _conversation_mode(db, request.source_conversation_id)
            modes = (request.run_mode,) if stored is None else (request.run_mode, stored)
            ceiling = mode_ceiling(modes)
            if not within_ceiling(spec.approval_mode, ceiling):
                raise ModeAboveCeilingError(ceiling)
            if agent_cap_reached(_active(db)):
                raise TooManyAgentSchedulesError
            # A chat deleted mid-run leaves no source to name.
            source = request.source_conversation_id if stored is not None else None
            return insert_schedule(db, spec, request.calling_chat_id, "agent", source)
