"""The process's one sink, and the helper its call sites use (task 366).

The engine has a single engine process and a single log folder, so the sink is
created once at start and read through :func:`sink`. A call site writes with
:func:`write_line`; with no sink set (a unit test, a tool process) it writes
nothing, so no call site needs a sink of its own.
"""

from datetime import UTC, datetime
from uuid import UUID

from maxd.diagnostics.lines import DiagnosticsLine
from maxd.diagnostics.sink import DiagnosticsSink

_sink_in_use: DiagnosticsSink | None = None


def set_sink(sink: DiagnosticsSink | None) -> None:
    """Make ``sink`` the process's sink; ``None`` turns writing off."""
    global _sink_in_use
    _sink_in_use = sink


def sink() -> DiagnosticsSink | None:
    """The process's sink, or ``None`` when nothing is set."""
    return _sink_in_use


def write_line(line: DiagnosticsLine) -> None:
    """Write one line to the process's sink; do nothing when there is none."""
    current = _sink_in_use
    if current is not None:
        current.write(line)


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
