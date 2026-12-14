"""Runs and their persisted events.

Every event a provider streams is persisted here before it is sent to any
SSE client, so a dropped connection can resume from ``Last-Event-ID`` with
no gaps and no repeats. ``run_events.id`` is a monotonic per-store event id.
"""

import json
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.diagnostics.current import write_run_end
from maxd.json_types import JsonObject
from maxd.providers.base import Done, Error
from maxd.providers.base import RunEvent as EventPayload
from maxd.providers.events import event_from_dict, event_to_dict
from maxd.run_summary import write_run_summary
from maxd.schedules.models import ApprovalMode
from maxd.store.approvals import expire_run_approvals
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect, initialize_database
from maxd.store.run_wake import notify_run_changed
from maxd.store.secret_requests import expire_run_secret_requests
from maxd.tool_steps import ToolStepEvent


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class Run:
    """A run row."""

    id: str
    conversation_id: str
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


@dataclass(frozen=True, slots=True)
class RunEvent:
    """One persisted run event, with its monotonic id."""

    id: int
    run_id: str
    type: str
    data: JsonObject
    created_at: str


type RunRow = tuple[
    str, str, str, str, str | None, ApprovalMode, str | None, str | None, str | None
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

    def create_run(self, conversation_id: str) -> Run:
        """Create a run in ``running`` status and return it."""
        self.initialize()
        run = Run(
            id=uuid.uuid4().hex,
            conversation_id=conversation_id,
            status="running",
            created_at=_utc_now(),
            finished_at=None,
        )
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
                (run.id, run.conversation_id, run.status, run.created_at),
            )
        return run

    def get_run(self, run_id: str) -> Run | None:
        """Return one run, or ``None`` when it does not exist."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "RunRow | None",
                connection.execute(
                    "SELECT id, conversation_id, status, created_at, finished_at"
                    " , approval_mode, provider, schedule_id, steered_into FROM runs WHERE id = ?",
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
                    " , approval_mode, provider, schedule_id, steered_into"
                    " FROM runs WHERE conversation_id = ? ORDER BY created_at ASC, id ASC",
                    (conversation_id,),
                ).fetchall(),
            )
        return [run_from_row(row) for row in rows]

    def terminal_error(self, run_id: str) -> Error | None:
        """The last ``error`` event of a run, or ``None`` when it has none."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "tuple[str] | None",
                connection.execute(
                    "SELECT data FROM run_events WHERE run_id = ? AND type = 'error'"
                    " ORDER BY id DESC LIMIT 1",
                    (run_id,),
                ).fetchone(),
            )
        if row is None:
            return None
        event = event_from_dict(cast(JsonObject, json.loads(row[0])))
        return event if isinstance(event, Error) else None

    def terminal_errors(self, run_ids: list[str]) -> dict[str, Error]:
        """The last ``error`` event of each run, in one indexed read.

        The messages route used to ask per failed run, and each ask
        scanned ``run_events``; the (run_id, id) index serves this.
        """
        if not run_ids:
            return {}
        placeholders = ", ".join("?" for _ in run_ids)
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[str, str]]",
                connection.execute(
                    "SELECT run_id, data FROM run_events"
                    f" WHERE run_id IN ({placeholders}) AND type = 'error' ORDER BY id ASC",
                    run_ids,
                ).fetchall(),
            )
        errors: dict[str, Error] = {}
        for run_id, data in rows:
            event = event_from_dict(cast(JsonObject, json.loads(data)))
            if isinstance(event, Error):
                errors[run_id] = event
        return errors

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
                    " , approval_mode, provider, schedule_id, steered_into"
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

        Returns ``False`` when the run is already terminal, so a stop or
        timeout racing a natural finish never writes a second terminal
        event. The status update guards the event insert in one
        transaction, so exactly one writer can win. This is the single
        place a stopped or timed-out run ends; a later approvals hook
        belongs here.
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
        data = event_to_dict(event)
        now = _utc_now()
        statuses = "('queued')" if queued_only else "('queued', 'running')"
        with closing(connect(self.database_path)) as connection, connection:
            cursor = connection.execute(
                "UPDATE runs SET status = ?, finished_at = ?"
                f" WHERE id = ? AND status IN {statuses}",
                ("error", now, run_id),
            )
            if cursor.rowcount == 0:
                return False
            # The update matched this row, so it is there to read.
            (created_at,) = cast(
                "tuple[str]",
                connection.execute(
                    "SELECT created_at FROM runs WHERE id = ?", (run_id,)
                ).fetchone(),
            )
            expire_run_approvals(connection, run_id, now)
            expire_run_secret_requests(connection, run_id, now)
            write_run_summary(connection, run_id, "", event.message)
            connection.execute(
                "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, ?, ?, ?)",
                (run_id, data["type"], json.dumps(data), now),
            )
        # Every end state reaches the sink here, once: a stop, the watchdog,
        # a crashed run and restart recovery. Before the notify, so a notify
        # that raises after the commit still leaves the run its line.
        write_run_end(run_id, event, created_at, now)
        notify_run_changed(self.database_path, run_id)
        return True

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

        The scheduled/private counterpart of the chat path's atomic
        completion: the guarded status update, the assistant message
        (linked to the run) and the terminal event share one transaction,
        so a crash cannot leave a reply without its event, or a terminal
        event on a run recovery would end a second time. Returns ``False``
        when the run is already terminal and nothing was written.
        """
        self.initialize()
        data = event_to_dict(event)
        now = _utc_now()
        with closing(connect(self.database_path)) as connection, connection:
            changed = connection.execute(
                "UPDATE runs SET status = ?, finished_at = ?"
                " WHERE id = ? AND status IN ('queued', 'running')",
                ("done" if isinstance(event, Done) else "error", now, run.id),
            )
            if changed.rowcount != 1:
                return False
            if reply:
                folded, turkish = search_keys(reply)
                connection.execute(
                    "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id,"
                    " search_text, search_text_tr, items_json, items_schema, tool_digest)"
                    " VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        uuid.uuid4().hex,
                        run.conversation_id,
                        reply,
                        now,
                        run.id,
                        folded,
                        turkish,
                        items_json,
                        items_schema,
                        tool_digest,
                    ),
                )
            connection.execute(
                "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, ?, ?, ?)",
                (run.id, data["type"], json.dumps(data), now),
            )
            write_run_summary(
                connection, run.id, reply, event.message if isinstance(event, Error) else None
            )
        # The natural end of a chat, scheduled or private run: the same single
        # place a stopped run ends, so a run has exactly one of these lines.
        # Before the notify, as in try_end_run.
        write_run_end(run.id, event, run.created_at, now)
        notify_run_changed(self.database_path, run.id)
        return True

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
