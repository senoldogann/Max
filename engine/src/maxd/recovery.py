"""Startup recovery for the runs a crash left in flight.

``docs/architecture/engine-api/crash-recovery.md`` ("Operations"): launchd keeps MaxAgent alive; on
start maxd marks the runs that were in flight as interrupted; no push is
sent. The pick is a pure function over run rows; the store adapter writes,
so the choice is testable without a database.
"""

import logging
from collections.abc import Iterable

from maxd.run_error_detail import INTERRUPTED_MESSAGE as INTERRUPTED_MESSAGE
from maxd.store.chat_queue import waiting_run_ids
from maxd.store.runs import Run, RunStore

#: Run statuses that mean "the engine was still working on it".
IN_FLIGHT_STATUSES: tuple[str, ...] = ("queued", "running")


def interrupted_runs(runs: Iterable[Run]) -> tuple[Run, ...]:
    """Pick the runs that were still in flight when the engine stopped."""
    return tuple(run for run in runs if run.status in IN_FLIGHT_STATUSES)


def recover_interrupted_runs(run_store: RunStore, logger: logging.Logger) -> int:
    """Mark previously started runs interrupted, leaving durable messages queued.

    Runs before the app serves anything, so no new run can be started
    between the read and the writes. Returns the number of recovered runs.
    """
    waiting = waiting_run_ids(run_store.database_path)
    runs = interrupted_runs(run for run in run_store.list_in_flight() if run.id not in waiting)
    for run in runs:
        run_store.interrupt_run(run.id, INTERRUPTED_MESSAGE)
    logger.info("runs_interrupted", extra={"count": len(runs)})
    return len(runs)
