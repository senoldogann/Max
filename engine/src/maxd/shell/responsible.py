"""Read responsible pids and start times from the macOS kernel (task 589).

Thin ctypes adapter over libSystem: ``proc_listallpids``,
``proc_listchildpids``, ``proc_pidinfo(PROC_PIDTBSDINFO)`` and the
private ``responsibility_get_pid_responsible_for_pid`` (the same family
the spawn helper's ``responsibility_spawnattrs_setdisclaim`` belongs
to). Selection is pure, in :mod:`maxd.shell.orphans`. Off macOS, or
when a symbol is missing, every read answers ``None`` and callers fall
back to the process-group and parentage kill alone.
"""

import ctypes
import ctypes.util
import os
import signal
import sys
import time
from collections.abc import Callable
from functools import cache

from maxd.shell.orphans import Anchor, ProcessEntry, orphan_targets

_PROC_PIDTBSDINFO = 3
_SZOMB = 5
#: How long the spawn waits for the helper's child to show.
_ANCHOR_WAIT_SECONDS = 0.5
_ANCHOR_POLL_SECONDS = 0.001
#: How long a sweep keeps killing what it finds before reporting.
_SWEEP_SECONDS = 1.0


class _BsdInfo(ctypes.Structure):
    """``struct proc_bsdinfo`` from ``<sys/proc_info.h>``."""

    _fields_ = (
        ("pbi_flags", ctypes.c_uint32),
        ("pbi_status", ctypes.c_uint32),
        ("pbi_xstatus", ctypes.c_uint32),
        ("pbi_pid", ctypes.c_uint32),
        ("pbi_ppid", ctypes.c_uint32),
        ("pbi_uid", ctypes.c_uint32),
        ("pbi_gid", ctypes.c_uint32),
        ("pbi_ruid", ctypes.c_uint32),
        ("pbi_rgid", ctypes.c_uint32),
        ("pbi_svuid", ctypes.c_uint32),
        ("pbi_svgid", ctypes.c_uint32),
        ("rfu_1", ctypes.c_uint32),
        ("pbi_comm", ctypes.c_char * 16),
        ("pbi_name", ctypes.c_char * 32),
        ("pbi_nfiles", ctypes.c_uint32),
        ("pbi_pgid", ctypes.c_uint32),
        ("pbi_pjobc", ctypes.c_uint32),
        ("e_tdev", ctypes.c_uint32),
        ("e_tpgid", ctypes.c_uint32),
        ("pbi_nice", ctypes.c_int32),
        ("pbi_start_tvsec", ctypes.c_uint64),
        ("pbi_start_tvusec", ctypes.c_uint64),
    )


@cache
def _libsystem() -> ctypes.CDLL | None:
    if sys.platform != "darwin":
        return None
    try:
        library = ctypes.CDLL(ctypes.util.find_library("System") or "/usr/lib/libSystem.B.dylib")
        responsible = library.responsibility_get_pid_responsible_for_pid
        library.proc_listallpids.argtypes = (ctypes.c_void_p, ctypes.c_int)
        library.proc_listchildpids.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_int)
        library.proc_pidinfo.argtypes = (
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint64,
            ctypes.c_void_p,
            ctypes.c_int,
        )
    except (OSError, AttributeError):
        return None
    responsible.argtypes = (ctypes.c_int,)
    responsible.restype = ctypes.c_int
    return library


def _pids(lister: Callable[[ctypes.c_void_p | None, int], int]) -> tuple[int, ...] | None:
    """Pids from a libproc lister that answers a count, with headroom."""
    estimate = lister(None, 0)
    if estimate < 0:
        return None
    capacity = estimate + 256
    buffer = (ctypes.c_int * capacity)()
    count = lister(ctypes.cast(buffer, ctypes.c_void_p), ctypes.sizeof(buffer))
    if count < 0:
        return None
    return tuple(pid for pid in buffer[: min(count, capacity)] if pid > 0)


def _bsd_info(library: ctypes.CDLL, pid: int) -> _BsdInfo | None:
    """A live process's BSD info; ``None`` for a zombie or a pid that
    is gone."""
    info = _BsdInfo()
    size = library.proc_pidinfo(pid, _PROC_PIDTBSDINFO, 0, ctypes.byref(info), ctypes.sizeof(info))
    if size != ctypes.sizeof(info) or info.pbi_status == _SZOMB:
        return None
    return info


def _micros(info: _BsdInfo) -> int:
    """A process's start time in microseconds since the epoch."""
    return int(info.pbi_start_tvsec) * 1_000_000 + int(info.pbi_start_tvusec)


def _started_us(library: ctypes.CDLL, pid: int) -> int | None:
    """A live process's start time in microseconds; ``None`` for a
    zombie or a pid that is gone."""
    info = _bsd_info(library, pid)
    return None if info is None else _micros(info)


def find_anchor(helper_pid: int) -> Anchor | None:
    """The helper's disclaimed child, read while it lives; ``None`` off
    macOS, when the child is not responsible for itself (never sweep a
    tree whose responsible pid is MaxAgent's), or when it exited before
    it could be read. A child still carrying the helper's name has not
    finished its spawn and may still name the helper's responsible pid,
    so it is read again until it execs. Blocking; callers run it in a
    thread."""
    library = _libsystem()
    if library is None:
        return None
    deadline = time.monotonic() + _ANCHOR_WAIT_SECONDS
    while time.monotonic() < deadline:
        helper = _bsd_info(library, helper_pid)
        children = _pids(lambda buffer, size: library.proc_listchildpids(helper_pid, buffer, size))
        if helper is None or children is None:
            return None
        for child in children:
            info = _bsd_info(library, child)
            if info is None:
                continue
            if library.responsibility_get_pid_responsible_for_pid(child) == child:
                return Anchor(child, _micros(info))
            if info.pbi_comm != helper.pbi_comm:
                return None
        time.sleep(_ANCHOR_POLL_SECONDS)
    return None


def process_table() -> tuple[ProcessEntry, ...] | None:
    """Every live process with its responsible pid and start time;
    ``None`` off macOS or when the list cannot be read."""
    library = _libsystem()
    if library is None:
        return None
    pids = _pids(library.proc_listallpids)
    if pids is None:
        return None
    entries: list[ProcessEntry] = []
    for pid in pids:
        started = _started_us(library, pid)
        responsible = library.responsibility_get_pid_responsible_for_pid(pid)
        if started is not None and responsible > 0:
            entries.append(ProcessEntry(pid, responsible, started))
    return tuple(entries)


def _signal_all(targets: tuple[int, ...], number: int) -> None:
    for target in targets:
        try:
            os.kill(target, number)
        except (ProcessLookupError, PermissionError):
            continue


def sweep_orphans(
    anchor: Anchor, table: Callable[[], tuple[ProcessEntry, ...] | None] = process_table
) -> bool:
    """Kill every process the job's anchor is responsible for, however
    it left the tree; True when one may remain (the table could not be
    read, or one outlived the sweep). Callers run it before the tree
    kill: the kernel names the anchor only while it lives, so the
    anchor is held stopped while orphans are stopped, killed and the
    table re-read until none is left, and is killed last. Blocking."""
    spared = frozenset({os.getpid(), os.getppid()})
    deadline = time.monotonic() + _SWEEP_SECONDS
    held = False
    try:
        while True:
            rows = table()
            if rows is None:
                return True
            targets = orphan_targets(anchor, rows, spared)
            if targets.anchor_lives and not held:
                _signal_all((anchor.pid,), signal.SIGSTOP)
                held = True
            if not targets.orphans:
                return False
            if time.monotonic() >= deadline:
                return True
            _signal_all(targets.orphans, signal.SIGSTOP)
            _signal_all(targets.orphans, signal.SIGKILL)
            time.sleep(0.02)
    finally:
        if held:
            _signal_all((anchor.pid,), signal.SIGKILL)
