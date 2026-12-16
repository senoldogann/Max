"""The terminal writes of a run: its status, event and end line, once.

Split out of ``store/runs.py`` along this seam (task 482): every way a run
ends that the store owns goes through one of these two functions, and each
writes the run's diagnostics end line before it notifies, so a notify that
raises after the commit still leaves the line. The caller passes its
notify in, as ``chat_queue`` passes its own, so the store's one wake-up
stays the caller's to name.
"""

from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.diagnostics.current import write_run_end
from maxd.providers.base import Done, Error
from maxd.providers.events import event_to_dict
from maxd.run_summary import write_run_summary
from maxd.store.approval_run import expire_run_approvals
from maxd.store.db import connect
from maxd.store.run_reply import ReplyItems, insert_reply, insert_terminal_event
from maxd.store.secret_requests import expire_run_secret_requests

type Notify = Callable[[Path, str], None]
"""How a terminal write wakes the run's watchers, after its line."""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def try_end_run(
    database_path: Path, run_id: str, event: Error, notify: Notify, *, queued_only: bool = False
) -> bool:
    """End an in-flight run with one terminal error event.

    Returns ``False`` when the run is already terminal, so a stop or
    timeout racing a natural finish never writes a second terminal
    event. The status update guards the event insert in one
    transaction, so exactly one writer can win. This is the single
    place a stopped or timed-out run ends; a later approvals hook
    belongs here. ``queued_only`` ends only a run still ``queued``:
    a started run ends through its stop path instead.
    """
    data = event_to_dict(event)
    now = _utc_now()
    statuses = "('queued')" if queued_only else "('queued', 'running')"
    with closing(connect(database_path)) as connection, connection:
        cursor = connection.execute(
            f"UPDATE runs SET status = ?, finished_at = ? WHERE id = ? AND status IN {statuses}",
            ("error", now, run_id),
        )
        if cursor.rowcount == 0:
            return False
        # The update matched this row, so it is there to read.
        created_at, conversation_id = cast(
            "tuple[str, str | None]",
            connection.execute(
                "SELECT created_at, conversation_id FROM runs WHERE id = ?", (run_id,)
            ).fetchone(),
        )
        expire_run_approvals(connection, run_id, now)
        expire_run_secret_requests(connection, run_id, now)
        # A stopped run has no text, but what it drew still reaches the owner.
        insert_reply(connection, run_id, conversation_id, "", now)
        insert_terminal_event(connection, run_id, data, now)
        if conversation_id is not None:
            write_run_summary(connection, run_id, "", event.message)
    # Every end state reaches the sink here, once: a stop, the watchdog,
    # a crashed run and restart recovery. Before the notify, so a notify
    # that raises after the commit still leaves the run its line.
    write_run_end(run_id, event, created_at, now)
    notify(database_path, run_id)
    return True


def finish_existing_run(
    database_path: Path,
    run_id: str,
    conversation_id: str | None,
    created_at: str,
    event: Error | Done,
    reply: str,
    items_json: str | None,
    items_schema: int | None,
    tool_digest: str | None,
    notify: Notify,
) -> bool:
    """Commit the reply, terminal event and status as one outcome.

    The scheduled/private counterpart of the chat path's atomic
    completion: the guarded status update, the assistant message
    (linked to the run) and the terminal event share one transaction,
    so a crash cannot leave a reply without its event, or a terminal
    event on a run recovery would end a second time. Returns ``False``
    when the run is already terminal and nothing was written.
    """
    data = event_to_dict(event)
    now = _utc_now()
    with closing(connect(database_path)) as connection, connection:
        changed = connection.execute(
            "UPDATE runs SET status = ?, finished_at = ?"
            " WHERE id = ? AND status IN ('queued', 'running')",
            ("done" if isinstance(event, Done) else "error", now, run_id),
        )
        if changed.rowcount != 1:
            return False
        insert_reply(
            connection,
            run_id,
            conversation_id,
            reply,
            now,
            ReplyItems(items_json, items_schema, tool_digest),
        )
        insert_terminal_event(connection, run_id, data, now)
        if conversation_id is not None:
            write_run_summary(
                connection, run_id, reply, event.message if isinstance(event, Error) else None
            )
    # The natural end of a chat, scheduled or private run: the same single
    # place a stopped run ends, so a run has exactly one of these lines.
    # Before the notify, as in try_end_run.
    write_run_end(run_id, event, created_at, now)
    notify(database_path, run_id)
    return True
