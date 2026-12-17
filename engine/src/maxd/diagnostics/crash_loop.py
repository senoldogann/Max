"""Consume MaxAgent's crash-loop marker on a healthy startup (task 838)."""

import logging
import os
import stat
from pathlib import Path
from typing import Protocol

CRASH_LOOP_MARKER = "engine-crash-loop"
"""The private marker MaxAgent writes after more than three starts in ten minutes."""
START_LIMIT = 3
"""More than this many starts in ten minutes is a crash loop."""
_MAX_MARKER_BYTES = 16

_LOG = logging.getLogger(__name__)


class CrashLoopNotifier(Protocol):
    """The notifier surface the marker consumer needs."""

    def engine_crash_loop(self, starts: int) -> None: ...


def read_crash_loop(log_dir: Path) -> int | None:
    """The recorded starts for a safe marker above the threshold, else ``None``."""
    path = log_dir / CRASH_LOOP_MARKER
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    except OSError as error:
        _LOG.warning("engine_crash_loop_unreadable", extra={"errno": error.errno})
        return None
    if not stat.S_ISREG(mode):
        return None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        data = os.read(descriptor, _MAX_MARKER_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(descriptor)
    if len(data) > _MAX_MARKER_BYTES or not data.endswith(b"\n"):
        return None
    digits = data[:-1]
    if not digits or len(digits) > 9 or not digits.isdigit():
        return None
    starts = int(digits)
    return starts if starts > START_LIMIT else None


def clear_crash_loop(log_dir: Path) -> None:
    """Remove the marker once its push has been queued and waited on."""
    path = log_dir / CRASH_LOOP_MARKER
    try:
        mode = path.lstat().st_mode
        if stat.S_ISREG(mode):
            path.unlink()
    except FileNotFoundError:
        return
    except OSError as error:
        _LOG.warning("engine_crash_loop_not_cleared", extra={"errno": error.errno})


def consume_crash_loop(log_dir: Path, notifier: CrashLoopNotifier) -> bool:
    """Queue one phone push for a pending crash-loop marker and clear it.

    Best effort and off the startup path: the push is only queued, never
    awaited, so a slow APNs answer or the notifier's other background work
    (the Live Activity sweep) cannot hold maxd before it listens, and a file
    error is logged instead of failing startup. A crash before the queued
    push goes out loses that one notice; the next loop writes a new marker.
    """
    starts = read_crash_loop(log_dir)
    if starts is None:
        return False
    _LOG.warning("engine_crash_loop", extra={"starts_last_10m": starts})
    notifier.engine_crash_loop(starts)
    clear_crash_loop(log_dir)
    return True
