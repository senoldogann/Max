"""End a run whose task crashed, saying what ended it."""

import logging
import sqlite3
from pathlib import Path
from typing import Literal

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


type CrashEnding = Literal["shutdown", "finalization", "nobody"]


def crashed_run_event(error: BaseException, ending: CrashEnding) -> Error | None:
    """The terminal event for a run whose task raised ``error``.

    ``None`` when a stop or watchdog finalization is ending the run:
    it cancels the task and waits on it, so it always writes after
    this done callback, with its own retry, and a failure there
    raises and logs. Writing here first stole that ending (task
    510): an owner stop read as a restart that never happened, and
    a watchdog timeout lost its event, streak and push. The crash
    itself is still logged by the caller.

    A shutdown cancel writes no ending of its own, so the crash
    keeps the ``interrupted`` event, which is true there. A final
    write that failed says the result could not be saved, whoever
    else was ending the run: it had already ended, unsaved.
    Otherwise nobody cancelled the run, so it ends ``transient``
    (the diagnostics ``failed``, not ``cancelled``) saying maxd
    could not finish it. Restart recovery is not this path and
    still ends its runs ``interrupted``.
    """
    if ending == "finalization":
        return None
    if isinstance(error, FinalWriteFailed):
        return Error("transient", NOT_SAVED_MESSAGE)
    if ending == "shutdown":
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
