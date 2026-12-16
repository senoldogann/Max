"""Startup recovery for the runs a crash left in flight.

``docs/architecture/engine-api/crash-recovery.md`` ("Operations"): launchd keeps MaxAgent alive; on
start maxd marks the runs that were in flight as interrupted; no push is
sent. The pick is a pure function over run rows; the store adapter writes,
so the choice is testable without a database.

A background memory pass (reflection, later review) is never owner-recovered: it
gets no reply and does not count in the recovered number. Its row is
still marked terminal here, with its own interrupted event, so a cut
pass cannot sit in flight forever and wedge stop-all, the active-runs
list or a settings restart; the next trigger simply starts a fresh
pass from the unchanged watermark.
"""

import logging
from collections.abc import Iterable

from maxd.run_error_detail import INTERRUPTED_MESSAGE as INTERRUPTED_MESSAGE
from maxd.store.chat_queue import waiting_run_ids
from maxd.store.message_drafts import MessageDraftStore
from maxd.store.runs import MEMORY_BACKGROUND_KINDS, Run, RunStore

#: Run statuses that mean "the engine was still working on it".
IN_FLIGHT_STATUSES: tuple[str, ...] = ("queued", "running")

#: The terminal event a reflection run cut off by a restart ends with.
REFLECTION_INTERRUPTED_MESSAGE = "The memory reflection pass was interrupted by a restart."


def interrupted_runs(runs: Iterable[Run]) -> tuple[Run, ...]:
    """Pick the owner runs that were still in flight when the engine stopped.

    Background memory passes (keyed on ``kind``, never on a NULL
    conversation) are not owner runs and never picked here;
    ``recover_interrupted_runs`` ends their rows separately.
    """
    return tuple(
        run
        for run in runs
        if run.status in IN_FLIGHT_STATUSES and run.kind not in MEMORY_BACKGROUND_KINDS
    )


def recover_interrupted_runs(run_store: RunStore, logger: logging.Logger) -> int:
    """Mark previously started runs interrupted, leaving durable messages queued.

    Runs before the app serves anything, so no new run can be started
    between the read and the writes. Returns the number of recovered
    owner runs; reflection rows are ended silently and not counted.
    """
    MessageDraftStore(run_store.database_path).interrupt_sends()
    waiting = waiting_run_ids(run_store.database_path)
    in_flight = [run for run in run_store.list_in_flight() if run.id not in waiting]
    runs = interrupted_runs(in_flight)
    for run in runs:
        run_store.interrupt_run(run.id, INTERRUPTED_MESSAGE)
    reflection = [
        run
        for run in in_flight
        if run.status in IN_FLIGHT_STATUSES and run.kind in MEMORY_BACKGROUND_KINDS
    ]
    for run in reflection:
        run_store.interrupt_run(run.id, REFLECTION_INTERRUPTED_MESSAGE)
    logger.info("runs_interrupted", extra={"count": len(runs), "reflection_count": len(reflection)})
    return len(runs)
