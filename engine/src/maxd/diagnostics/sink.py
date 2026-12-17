"""The sink itself: one JSON line per event, in a file of its own (task 366).

The file is not ``maxd.log``: that log carries exception text and interpolated
messages, and a support bundle must never carry either. The sink writes typed
lines only (see :mod:`maxd.diagnostics.lines`), so what leaves the Mac is a
closed set of fields.

A failed sink write never fails a run. It is counted, and logged once per
state change as ``diagnostics_sink_failed`` with its ``errno``; the manifest of
a later change reports the count.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import threading
from collections.abc import Callable, Generator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from maxd.diagnostics.lines import LINES, DiagnosticsLine, RequestAnswered
from maxd.diagnostics.request_rollup import RequestRollup

if TYPE_CHECKING:
    from maxd.diagnostics.sources import SourceFile

SINK_FILE_NAME = "diagnostics.jsonl"
"""The sink's file, inside the engine's log folder."""
MAX_BYTES = 8 * 1024 * 1024
"""The size one file may reach before the sink rotates it."""
BACKUP_COUNT = 3
"""How many older files the sink keeps."""
DIR_MODE = 0o700
"""The folder holds this engine's own lines and nothing else."""
FILE_MODE = 0o600
"""The mode the sink sets on every file it opens, a rotation included."""

_LOG = logging.getLogger(__name__)


def line_kind(line: DiagnosticsLine) -> str:
    """The line's kind, from its class name: ``RunAdmitted`` is ``run_admitted``."""
    name = type(line).__name__
    return "".join(
        f"_{character.lower()}" if character.isupper() else character for character in name
    ).lstrip("_")


def is_sink_line(line: object) -> bool:
    """Whether ``line`` is one of the sink's own kinds."""
    return isinstance(line, LINES)


class DiagnosticsSink:
    """Writes the sink's typed lines, and never raises at its caller."""

    def __init__(self, directory: Path, clock: Callable[[], datetime]) -> None:
        self._directory = directory
        self._path = directory / SINK_FILE_NAME
        self._clock = clock
        self._failed_writes = 0
        self._unbuilt_lines = 0
        self._failing = False
        # Lines arrive from the event loop and from worker threads (the store's
        # terminal writes run under ``asyncio.to_thread``), so one write at a
        # time: two writers must not both rotate a full file.
        self._lock = threading.Lock()
        self._requests = RequestRollup(directory, clock)

    @property
    def request_rollup(self) -> RequestRollup:
        """The per-minute rollup of ``request_answered`` lines."""
        return self._requests

    @property
    def failures(self) -> int:
        """Raw sink failures and missed rollup observations."""
        return self._failed_writes + self._unbuilt_lines + self._requests.failures

    @property
    def failed_writes(self) -> int:
        """How many built lines the file refused."""
        return self._failed_writes

    @property
    def unbuilt_lines(self) -> int:
        """How many lines were never built, so there was nothing to write.

        Kept apart from :attr:`failed_writes` so a manifest reader can
        tell a broken file from a row whose line could not be built;
        :attr:`failures` stays the sum both readers already use.
        """
        return self._unbuilt_lines

    def record_restart(self) -> None:
        """Queue one engine restart for the daily rollup; never raises."""
        self._requests.record_restart(self._clock())

    @contextmanager
    def open_snapshot(self) -> Generator[tuple[SourceFile, ...]]:
        """Pin the source prefix under the write lock; never hold it while reading."""
        from maxd.diagnostics.sources import open_sources

        with ExitStack() as stack:
            with self._lock:
                sources = stack.enter_context(open_sources(self._directory))
            yield sources

    def write(self, line: DiagnosticsLine) -> None:
        """Append ``line`` with its ``at`` and ``kind``; a failure is counted, never raised."""
        if not is_sink_line(line):
            raise TypeError("The sink writes its own line kinds only.")
        now = self._clock()
        data = self._render(line, now)
        with self._lock:
            try:
                self._append(data)
            except OSError as error:
                self._count(error)
                return
            self._recover()
        if isinstance(line, RequestAnswered):
            self._requests.offer(line, now)

    def count_unwritten(self) -> None:
        """Count one line its caller could not build, so there is nothing to write."""
        with self._lock:
            self._unbuilt_lines += 1

    def _render(self, line: DiagnosticsLine, now: datetime) -> bytes:
        """One line: ``at``, ``kind``, then the line's own fields."""
        payload: dict[str, object] = {
            "at": now.astimezone(UTC).isoformat(),
            "kind": line_kind(line),
            **asdict(line),
        }
        return (json.dumps(payload, separators=(",", ":")) + "\n").encode()

    def _append(self, data: bytes) -> None:
        """Append ``data``, rotating first when the current file is full.

        A short write is finished with the rest of the line, so a line is
        written whole or the write raises (and is counted as a failure).
        A write that returns 0 raises instead of spinning under the lock,
        and a write that raises part-way truncates the file back to the
        size it had before, so no torn line is left for the next one.
        """
        self._directory.mkdir(parents=True, exist_ok=True, mode=DIR_MODE)
        if self._path.exists() and self._path.stat().st_size + len(data) > MAX_BYTES:
            self._rotate()
        # O_NOFOLLOW: the sink writes a regular file, never through a link.
        descriptor = os.open(
            self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, FILE_MODE
        )
        try:
            os.fchmod(descriptor, FILE_MODE)
            size_before = os.fstat(descriptor).st_size
            written = 0
            try:
                while written < len(data):
                    count = os.write(descriptor, data[written:])
                    if count == 0:
                        raise OSError(errno.EIO, "diagnostics sink write returned 0")
                    written += count
            except OSError:
                os.ftruncate(descriptor, size_before)
                raise
        finally:
            os.close(descriptor)

    def _rotate(self) -> None:
        """Shift the files one place back and drop the oldest."""
        (self._path.with_name(f"{SINK_FILE_NAME}.{BACKUP_COUNT}")).unlink(missing_ok=True)
        for number in range(BACKUP_COUNT - 1, 0, -1):
            source = self._path.with_name(f"{SINK_FILE_NAME}.{number}")
            if source.exists():
                source.replace(self._path.with_name(f"{SINK_FILE_NAME}.{number + 1}"))
        self._path.replace(self._path.with_name(f"{SINK_FILE_NAME}.1"))

    def _count(self, error: OSError) -> None:
        """Count one failed write, and log the state change once."""
        self._failed_writes += 1
        if not self._failing:
            self._failing = True
            _LOG.warning("diagnostics_sink_failed", extra={"errno": error.errno})

    def _recover(self) -> None:
        """Log the state change once, when a write succeeds again."""
        if self._failing:
            self._failing = False
            _LOG.info("diagnostics_sink_recovered", extra={"failures": self.failures})
