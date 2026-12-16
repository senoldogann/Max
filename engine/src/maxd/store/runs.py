"""Runs and their persisted events.

Every event a provider streams is persisted here before it is sent to any
SSE client, so a dropped connection can resume from ``Last-Event-ID`` with
no gaps and no repeats. ``run_events.id`` is a monotonic per-store event id.
"""

import json
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from maxd.json_types import JsonObject
from maxd.providers.base import Done, Error
from maxd.providers.base import RunEvent as EventPayload
from maxd.providers.events import event_from_dict, event_to_dict
from maxd.schedules.models import ApprovalMode
from maxd.store import run_terminal
from maxd.store.db import connect, initialize_database
from maxd.store.run_errors import terminal_error, terminal_errors
from maxd.store.run_wake import notify_run_changed
from maxd.store.start_policy import StartPolicy
from maxd.tool_steps import ToolStepEvent


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


#: What a run is, persisted in ``runs.kind``; the launcher's watchdog
#: kinds (``api.run_limits``) are these same values. Activity and the
#: other owner-facing filters key on this, never on a NULL
#: conversation. ``memory_review`` is admitted ahead of its pass,
#: which shares the reflection pass's single-flight slot.
type RunKind = Literal[
    "chat", "scheduled", "tidy", "text_job", "memory_reflection", "memory_review"
]

#: Background memory passes: no conversation, no Activity row, never
#: owner-recovered.
MEMORY_BACKGROUND_KINDS: frozenset[str] = frozenset({"memory_reflection", "memory_review"})


@dataclass(frozen=True, slots=True)
class Run:
    """A run row."""

    id: str
    #: ``None`` only for a memory reflection run, which has no
    #: conversation; every owner-facing run names its chat.
    conversation_id: str | None
    status: str
    created_at: str
    finished_at: str | None
    approval_mode: ApprovalMode = "full_auto"
    provider: str | None = None
    schedule_id: str | None = None
    #: The running chat run that took this run's owner message in at a
    #: tool boundary (task 340); ``None`` for every run that ran itself.
    steered_into: str | None = None
    #: Written when the run ends (task 539); ``None`` while it runs and
    #: for runs that ended before migration 30.
    activity_title: str | None = None
    activity_outcome: str | None = None
    activity_narrative: str | None = None
    #: The persisted discriminator; see ``RunKind``.
    kind: RunKind = "chat"
    #: Ephemeral admission metadata, never a column or a row identity field.
    start_policy: StartPolicy | None = field(default=None, repr=False, compare=False, kw_only=True)

    def require_conversation_id(self) -> str:
        """Only background memory passes can lack a conversation."""
        if self.conversation_id is None:
            raise ValueError(f"run {self.id} has no conversation")
        return self.conversation_id


@dataclass(frozen=True, slots=True)
class RunEvent:
    """One persisted run event, with its monotonic id."""

    id: int
    run_id: str
    type: str
    data: JsonObject
    created_at: str


type RunRow = tuple[
    str,
    str | None,
    str,
    str,
    str | None,
    ApprovalMode,
    str | None,
    str | None,
    str | None,
    RunKind,
]


def run_from_row(row: RunRow) -> Run:
    (
        run_id,
        conversation_id,
        status,
        created_at,
        finished_at,
        approval_mode,
        provider,
        schedule_id,
        steered_into,
        kind,
    ) = row
    return Run(
        id=run_id,
        conversation_id=conversation_id,
        status=status,
        created_at=created_at,
        finished_at=finished_at,
        approval_mode=approval_mode,
        provider=provider,
        schedule_id=schedule_id,
        steered_into=steered_into,
        kind=kind,
    )


def _row_to_event(row: tuple[int, str, str, str, str]) -> RunEvent:
    event_id, run_id, event_type, data_json, created_at = row
    data = cast(JsonObject, json.loads(data_json))
    return RunEvent(
        id=event_id,
        run_id=run_id,
        type=event_type,
        data=data,
        created_at=created_at,
    )


@dataclass(frozen=True, slots=True)
class RunStore:
    """The runs and run_events tables in the engine SQLite store."""

    database_path: Path

    def initialize(self) -> None:
        """Create the store and apply migrations if needed."""
        initialize_database(self.database_path)

    def create_run(self, conversation_id: str | None, kind: RunKind = "chat") -> Run:
        """Create a run in ``running`` status and return it."""
        self.initialize()
        run = Run(
            id=uuid.uuid4().hex,
            conversation_id=conversation_id,
            status="running",
            created_at=_utc_now(),
            finished_at=None,
            kind=kind,
        )
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at, kind)"
                " VALUES (?, ?, ?, ?, ?)",
                (run.id, run.conversation_id, run.status, run.created_at, run.kind),
            )
        return run

    def mark_instant(self, run_id: str) -> None:
        """Mark a claimed run instant (task 691), so it is never resumable."""
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("UPDATE runs SET instant = 1 WHERE id = ?", (run_id,))

    def get_run(self, run_id: str) -> Run | None:
        """Return one run, or ``None`` when it does not exist."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "RunRow | None",
                connection.execute(
                    "SELECT id, conversation_id, status, created_at, finished_at"
                    " , approval_mode, provider, schedule_id, steered_into, kind"
                    " FROM runs WHERE id = ?",
                    (run_id,),
                ).fetchone(),
            )
        return None if row is None else run_from_row(row)

    def list_runs(self, conversation_id: str) -> list[Run]:
        """List a conversation's runs in creation order."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[RunRow]",
                connection.execute(
                    "SELECT id, conversation_id, status, created_at, finished_at"
                    " , approval_mode, provider, schedule_id, steered_into, kind"
                    " FROM runs WHERE conversation_id = ? ORDER BY created_at ASC, id ASC",
                    (conversation_id,),
                ).fetchall(),
            )
        return [run_from_row(row) for row in rows]

    def list_for_schedule(self, schedule_id: str, limit: int) -> list[Run]:
        """List one schedule's runs, newest first, at most ``limit`` rows."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[RunRow]",
                connection.execute(
                    "SELECT id, conversation_id, status, created_at, finished_at"
                    " , approval_mode, provider, schedule_id, steered_into, kind"
                    " FROM runs WHERE schedule_id = ?"
                    " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                    (schedule_id, limit),
                ).fetchall(),
            )
        return [run_from_row(row) for row in rows]

    def terminal_error(self, run_id: str) -> Error | None:
        """The last ``error`` event of a run, or ``None`` when it has none."""
        self.initialize()
        return terminal_error(self.database_path, run_id)

    def terminal_errors(self, run_ids: list[str]) -> dict[str, Error]:
        """The last ``error`` event of each run, in one indexed read."""
        return terminal_errors(self.database_path, run_ids)

    def append_event(self, run_id: str, event: EventPayload) -> int:
        """Persist one event and return its monotonic event id.

        Returns 0 when the run is already terminal (or gone): no stream
        event may land after the terminal event. The status check shares
        the insert's transaction, so a stop ending the run and a late
        delta racing it cannot both write, in either order.
        """
        self.initialize()
        data = event_to_dict(event)
        with closing(connect(self.database_path)) as connection, connection:
            cursor = connection.execute(
                "INSERT INTO run_events (run_id, type, data, created_at)"
                " SELECT ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM runs"
                " WHERE id = ? AND status IN ('queued', 'running'))",
                (run_id, data["type"], json.dumps(data), _utc_now(), run_id),
            )
            if cursor.rowcount == 0:
                return 0
            event_id = cursor.lastrowid
        if event_id is None:
            raise RuntimeError("run event insert returned no row id")
        notify_run_changed(self.database_path, run_id)
        return event_id

    def record_prompt_version(self, run_id: str, version: int) -> None:
        """Record the system prompt version a run was built with."""
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("UPDATE runs SET prompt_version = ? WHERE id = ?", (version, run_id))

    def prompt_version(self, run_id: str) -> int | None:
        """The system prompt version a run was built with; ``None`` when it
        was not built with Max's system prompt, or ran before versions."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "tuple[int | None] | None",
                connection.execute(
                    "SELECT prompt_version FROM runs WHERE id = ?", (run_id,)
                ).fetchone(),
            )
        return None if row is None else row[0]

    def list_events(self, run_id: str, after_id: int) -> list[RunEvent]:
        """List a run's events with id above ``after_id``, in id order."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[int, str, str, str, str]]",
                connection.execute(
                    "SELECT id, run_id, type, data, created_at FROM run_events"
                    " WHERE run_id = ? AND id > ? ORDER BY id ASC",
                    (run_id, after_id),
                ).fetchall(),
            )
        return [_row_to_event(row) for row in rows]

    def event_types(self, run_id: str) -> list[str]:
        """The run's event types in id order; type only, never event text."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[str]]",
                connection.execute(
                    "SELECT type FROM run_events WHERE run_id = ? ORDER BY id ASC", (run_id,)
                ).fetchall(),
            )
        return [row[0] for row in rows]

    def stream_batch(self, run_id: str, after_id: int) -> tuple[str | None, bool, list[RunEvent]]:
        """Read the claim and events from one snapshot of an initialized store."""
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN")
            row = cast(
                "tuple[str, int] | None",
                db.execute(
                    "SELECT status, chat_started FROM runs WHERE id = ?", (run_id,)
                ).fetchone(),
            )
            if row is None:
                return None, False, []
            rows = cast(
                "list[tuple[int, str, str, str, str]]",
                db.execute(
                    "SELECT id, run_id, type, data, created_at FROM run_events"
                    " WHERE run_id = ? AND id > ? ORDER BY id ASC",
                    (run_id, after_id),
                ).fetchall(),
            )
        return row[0], bool(row[1]), [_row_to_event(item) for item in rows]

    def list_in_flight(self) -> list[Run]:
        """List the runs that have not reached a terminal status, oldest first."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[RunRow]",
                connection.execute(
                    "SELECT id, conversation_id, status, created_at, finished_at"
                    " , approval_mode, provider, schedule_id, steered_into, kind"
                    " FROM runs WHERE status IN ('queued', 'running') ORDER BY created_at ASC",
                ).fetchall(),
            )
        return [run_from_row(row) for row in rows]

    def interrupt_run(self, run_id: str, message: str) -> None:
        """End an in-flight run: one ``interrupted`` error event, then the error status.

        Both writes share one transaction, so a crash between them cannot
        leave a terminal event on a run that still looks in flight.
        """
        self.try_interrupt_run(run_id, message)

    def try_interrupt_run(self, run_id: str, message: str) -> bool:
        """End an in-flight run with one ``interrupted`` error event."""
        return self.try_end_run(run_id, Error(code="interrupted", message=message))

    def try_end_run(self, run_id: str, event: Error) -> bool:
        """End an in-flight run with one terminal error event.

        The write itself is ``run_terminal.try_end_run``; see there for
        the one-winner rule. ``False`` when the run is already terminal.
        """
        return self._try_end_run(run_id, event, queued_only=False)

    def try_end_queued_run(self, run_id: str, event: Error) -> bool:
        """End a run only while it is still ``queued``.

        Returns ``False`` when the run has started or is already
        terminal, writing nothing: a started run ends through its stop
        path, which also ends its task and broker state, so ending a
        held waiting message must never reach a ``running`` row.
        """
        return self._try_end_run(run_id, event, queued_only=True)

    def _try_end_run(self, run_id: str, event: Error, *, queued_only: bool) -> bool:
        self.initialize()
        return run_terminal.try_end_run(
            self.database_path, run_id, event, notify_run_changed, queued_only=queued_only
        )

    def finish_existing_run(
        self,
        run: Run,
        event: Error | Done,
        reply: str,
        items_json: str | None = None,
        items_schema: int | None = None,
        tool_digest: str | None = None,
    ) -> bool:
        """Commit the reply, terminal event and status as one outcome.

        The write itself is ``run_terminal.finish_existing_run``; see
        there. ``False`` when the run is already terminal.
        """
        self.initialize()
        return run_terminal.finish_existing_run(
            self.database_path,
            run.id,
            run.conversation_id,
            run.created_at,
            event,
            reply,
            items_json,
            items_schema,
            tool_digest,
            notify_run_changed,
        )

    def list_tool_steps(self, run_id: str) -> list[ToolStepEvent] | None:
        """A run's recorded steps in order, or ``None`` for no such run.

        Only ``tool_step`` events: the account the run sheet shows,
        never raw arguments or page text (task 539).
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            exists = connection.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone()
            if exists is None:
                return None
            rows = cast(
                "list[tuple[str]]",
                connection.execute(
                    "SELECT data FROM run_events WHERE run_id = ? AND type = 'tool_step'"
                    " ORDER BY id ASC LIMIT 500",
                    (run_id,),
                ).fetchall(),
            )
        steps: list[ToolStepEvent] = []
        for (data_json,) in rows:
            event = event_from_dict(cast(JsonObject, json.loads(data_json)))
            if isinstance(event, ToolStepEvent):
                steps.append(event)
        return steps

    def has_vault_fill(self, host: str, kinds: tuple[str, ...]) -> bool:
        """Whether a ``vault_fill`` of ``kinds`` landed on ``host`` (376).

        A failed fill wrote no event, so the next fill asks again.
        """
        self.initialize()
        marks = ", ".join("?" for _ in kinds)
        with closing(connect(self.database_path)) as connection:
            row = connection.execute(
                "SELECT 1 FROM run_events WHERE type = 'vault_fill'"
                " AND json_extract(data, '$.host') = ?"
                f" AND json_extract(data, '$.kind') IN ({marks}) LIMIT 1",
                (host, *kinds),
            ).fetchone()
        return row is not None

    def read_event(self, event_id: int) -> EventPayload | None:
        """Read one persisted event back as a typed event, if it exists."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "tuple[str] | None",
                connection.execute(
                    "SELECT data FROM run_events WHERE id = ?",
                    (event_id,),
                ).fetchone(),
            )
        if row is None:
            return None
        return event_from_dict(cast(JsonObject, json.loads(row[0])))
