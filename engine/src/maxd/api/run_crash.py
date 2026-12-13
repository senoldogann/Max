"""End a run whose task crashed, saying what ended it."""

import logging
import sqlite3
from pathlib import Path

from maxd.providers.base import Error
from maxd.run_error_detail import CRASHED_MESSAGE, INTERRUPTED_MESSAGE, NOT_SAVED_MESSAGE
from maxd.store import RunStore

logger = logging.getLogger(__name__)


class FinalWriteFailed(Exception):
    """The shielded commit of a finished run raised; nobody stopped it.

    Raised in place of the commit's own error (kept as its cause) so the
    launcher can tell a result that could not be saved from a run task
    that crashed for another reason, and end the row saying so.
    """


def crashed_run_event(error: BaseException, stopping: bool) -> Error:
    """The terminal event for a run whose task raised ``error``.

    A final write that failed says the result could not be saved,
    whoever was ending the run: it had already ended, unsaved. A task
    that raised for another reason while a stop, the watchdog or a
    shutdown was ending the run keeps the ``interrupted`` event that
    crash has always had. For a stop or the watchdog this write comes
    first, and the finalization's guarded write finds the row already
    ended; a shutdown writes no ending of its own. Otherwise nobody
    cancelled the run, so it ends ``transient`` (the diagnostics
    ``failed``, not ``cancelled``) saying maxd could not finish it.
    Restart recovery is not this path and still ends its runs
    ``interrupted``.
    """
    if isinstance(error, FinalWriteFailed):
        return Error("transient", NOT_SAVED_MESSAGE)
    if stopping:
        return Error("interrupted", INTERRUPTED_MESSAGE)
    return Error("transient", CRASHED_MESSAGE)


def end_crashed_run(database_path: Path, run_id: str, event: Error) -> None:
    """End a crashed run's row with ``event``, retrying once.

    The store's guarded write is the run's single terminal write: a run
    a stop already ended keeps that ending. A row left ``running``
    blocks its chat's queue until a restart, so a transient store error
    gets one more try. A second failure is logged with the run id;
    restart recovery then ends the row.
    """
    store = RunStore(database_path)
    try:
        store.try_end_run(run_id, event)
        return
    except (sqlite3.Error, OSError) as error:
        logger.warning(
            "run_crash_end_retry",
            extra={"run_id": run_id, "error_type": type(error).__name__},
        )
    try:
        store.try_end_run(run_id, event)
    except (sqlite3.Error, OSError) as error:
        logger.error(
            "run_crash_end_failed",
            extra={"run_id": run_id, "error_type": type(error).__name__},
            exc_info=error,
        )
