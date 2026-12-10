"""Startup recovery for the runs a crash left in flight.

``docs/architecture.md`` ("Operations"): launchd keeps MaxAgent alive; on
start maxd marks the runs that were in flight as interrupted and tells the
owner. The pick is a pure function over run rows; the store adapter writes,
so the choice is testable without a database.
"""

import logging
from collections.abc import Iterable

from maxd.store.runs import Run, RunStore

#: Run statuses that mean "the engine was still working on it".
IN_FLIGHT_STATUSES: tuple[str, ...] = ("queued", "running")

#: The message that ends an interrupted run's event stream.
INTERRUPTED_MESSAGE = "maxd stopped before this run finished"


def interrupted_runs(runs: Iterable[Run]) -> tuple[Run, ...]:
    """Pick the runs that were still in flight when the engine stopped."""
    return tuple(run for run in runs if run.status in IN_FLIGHT_STATUSES)


def recover_interrupted_runs(run_store: RunStore, logger: logging.Logger) -> int:
    """Mark every in-flight run interrupted and log the count.

    Runs before the app serves anything, so no new run can be started
    between the read and the writes. Returns the number of recovered runs.
    """
    runs = interrupted_runs(run_store.list_in_flight())
    for run in runs:
        run_store.interrupt_run(run.id, INTERRUPTED_MESSAGE)
    logger.info("runs_interrupted", extra={"count": len(runs)})
    return len(runs)
