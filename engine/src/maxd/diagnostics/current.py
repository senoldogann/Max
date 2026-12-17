"""The process's one sink, and the helper its call sites use (task 366).

The engine has a single engine process and a single log folder, so the sink is
created once at start and read through :func:`sink`. A call site writes with
:func:`write_line`; with no sink set (a unit test, a tool process) it writes
nothing, so no call site needs a sink of its own.
"""

import logging
from datetime import UTC, datetime
from uuid import UUID

from maxd.diagnostics.lines import DiagnosticsLine
from maxd.diagnostics.run_lines import run_end_line
from maxd.diagnostics.sink import DiagnosticsSink
from maxd.providers.base import Done, Error

_LOG = logging.getLogger(__name__)

_sink_in_use: DiagnosticsSink | None = None


def set_sink(sink: DiagnosticsSink | None) -> None:
    """Make ``sink`` the process's sink; ``None`` turns writing off."""
    global _sink_in_use
    previous, _sink_in_use = _sink_in_use, sink
    if previous is not None and previous is not sink:
        previous.request_rollup.close()


def sink() -> DiagnosticsSink | None:
    """The process's sink, or ``None`` when nothing is set."""
    return _sink_in_use


def write_line(line: DiagnosticsLine) -> None:
    """Write one line to the process's sink; do nothing when there is none."""
    current = _sink_in_use
    if current is not None:
        current.write(line)


def record_restart() -> None:
    """Count this engine start in the daily rollup when a sink is set."""
    current = _sink_in_use
    if current is not None:
        current.record_restart()


def write_run_end(run_id: str, event: Done | Error, created_at: str, finished_at: str) -> None:
    """Write the run's end line; a row whose times give no duration gets none.

    The store calls this after the run's end is committed, so nothing here may
    raise at the stop, the natural finish or the restart recovery that ended
    the run. A ``created_at`` that cannot be read is logged as
    ``run_end_line_unbuilt`` with the row's own value and counted as an
    unbuilt line, apart from the sink's failed writes. No line is written:
    the file never carries a duration nobody measured.
    """
    try:
        line = run_end_line(run_id, event, created_at, finished_at)
    except ValueError:
        _LOG.exception("run_end_line_unbuilt", extra={"run_id": run_id, "created_at": created_at})
        current = _sink_in_use
        if current is not None:
            current.count_unwritten()
        return
    write_line(line)


def request_id_of(raw: str | None) -> str | None:
    """``raw`` as a request id, or ``None`` when it is not a 36-character UUID.

    The header is the app's own text, so it is judged before it reaches a line:
    a value that is not a UUID is not a request id and is written as no id.
    """
    if raw is None or len(raw) != 36:
        return None
    try:
        return str(UUID(raw))
    except ValueError:
        return None


def utc_now() -> datetime:
    """The clock the sink stamps every line with."""
    return datetime.now(UTC)
