"""Who holds a Chrome profile: the ``SingletonLock`` pid, read only.

Chrome points the lock symlink at ``<hostname>-<pid>`` while it runs
on a profile. The import and the sign-in window refuse while a live
pid holds either profile, and the runs' session refuses to launch
over a held one; a lock that cannot be read proves nothing, so it
refuses too.

A lock a crashed Chrome left behind names a pid the system may since
have reused for an unrelated process, which then read as holding the
profile until it quit or the machine rebooted (task 715). So the pid
holds only while it is a Chrome process, or — on this host, where the
lock was written — while its executable cannot be read and nothing
proves it is not Chrome. A lock naming another host is stale unless
its pid is a Chrome process here (the hostname changed under a
running Chrome).
"""

import ctypes
import os
import socket
import sys
from pathlib import Path

from maxd.browser.profile.errors import (
    ChromeRunningError,
    CookieImportError,
    MaxProfileHeldError,
)

SINGLETON_LOCK_NAME = "SingletonLock"


def _lock_owner(user_data_dir: Path) -> tuple[str | None, int] | None:
    """The host and pid a ``SingletonLock`` symlink points at, if readable.

    ``None`` means no lock; a lock whose pid cannot be parsed raises
    :class:`CookieImportError`, as it cannot prove Chrome quit. A lock
    naming no host answers ``None`` for it.
    """
    lock = user_data_dir / SINGLETON_LOCK_NAME
    if not lock.is_symlink():
        if lock.exists():
            raise CookieImportError("SingletonLock is not a symlink; its owner is unknown")
        return None
    target = os.readlink(lock)
    hostname, separator, tail = target.rpartition("-")
    pid_text = tail if separator else target
    if not pid_text.isdigit():
        raise CookieImportError("SingletonLock does not name a pid; its owner is unknown")
    return (hostname if separator and hostname else None), int(pid_text)


def _same_host(hostname: str | None) -> bool:
    """Whether ``hostname`` names this host, as Chrome wrote it or not.

    Chrome records ``gethostname()``; the same host may also be spelled
    with or without its ``.local`` suffix, in either case.
    """
    if hostname is None:
        return True
    return _host_key(hostname) == _host_key(socket.gethostname())


def _host_key(hostname: str) -> str:
    key = hostname.casefold().rstrip(".")
    return key.removesuffix(".local")


#: PROC_PIDPATHINFO_MAXSIZE: 4 * MAXPATHLEN, as in ``files/bundle.py``.
_PID_PATH_BYTES = 4 * 1024


def _process_executable(pid: int) -> str | None:
    """The executable path of ``pid``, or ``None`` when it cannot be read.

    Blocking. macOS reads it with ``proc_pidpath``; Linux, where the
    tests also run, with ``/proc``. Anywhere else, and for a process
    of another user, it is unknown — never a guess.
    """
    if sys.platform == "darwin":
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        buffer = ctypes.create_string_buffer(_PID_PATH_BYTES)
        length = int(libproc.proc_pidpath(pid, buffer, _PID_PATH_BYTES))
        return os.fsdecode(buffer.raw[:length]) if length > 0 else None
    if sys.platform.startswith("linux"):
        try:
            return os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)")
        except OSError:
            return None
    return None


def _is_chrome_executable(executable: str | None) -> bool:
    """Whether ``executable`` is a Chrome or Chromium main process.

    Branded Chrome, the bundled Chromium and Playwright's headless
    shell are the processes Max and the owner run on a profile.
    """
    if executable is None:
        return False
    name = Path(executable).name.casefold()
    return "chrome" in name or "chromium" in name or name == "headless_shell"


def _pid_is_live(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (ProcessLookupError, OverflowError):
        return False
    return True


def profile_holder_pid(user_data_dir: Path) -> int | None:
    """The live pid holding ``user_data_dir``, or ``None`` when free.

    An unreadable lock raises :class:`CookieImportError`: it cannot
    prove the profile is free.
    """
    owner = _lock_owner(user_data_dir)
    if owner is None:
        return None
    hostname, pid = owner
    if not _pid_is_live(pid):
        return None
    executable = _process_executable(pid)
    if _is_chrome_executable(executable):
        return pid
    if executable is not None or not _same_host(hostname):
        # A live pid that is provably not Chrome is a reused pid, and
        # a lock from another host whose pid is not Chrome here is
        # stale; neither holds the profile (task 715).
        return None
    return pid


def refuse_while_chrome_runs(source_user_data_dir: Path) -> None:
    """Refuse while the owner's Chrome holds the profile; shared by every import (task 678)."""
    try:
        pid = profile_holder_pid(source_user_data_dir)
    except CookieImportError as error:
        raise ChromeRunningError(
            f"Chrome may be running: {error}; quit Chrome and retry"
        ) from error
    if pid is not None:
        raise ChromeRunningError(
            f"Chrome is running (pid {pid}) and holds the source profile; "
            "quit Chrome before importing sign-ins"
        )


def refuse_while_max_profile_held(max_user_data_dir: Path) -> None:
    """Refuse profile work while a Chrome holds Max's own profile."""
    try:
        pid = profile_holder_pid(max_user_data_dir)
    except CookieImportError as error:
        raise MaxProfileHeldError(
            f"Max's browser profile may be open: {error}; quit that Chrome window and retry"
        ) from error
    if pid is not None:
        raise MaxProfileHeldError(
            f"Max's browser profile is open in another Chrome (pid {pid}); "
            "quit that window before importing sign-ins"
        )


def refuse_launch_over_held_profile(max_user_data_dir: Path) -> None:
    """Refuse to launch the runs' Chrome over a profile another Chrome holds.

    The owner's sign-in window holds Max's profile until it is quit;
    launching over it would fail inside Playwright with no useful word.
    """
    try:
        pid = profile_holder_pid(max_user_data_dir)
    except CookieImportError as error:
        raise MaxProfileHeldError(
            f"Max's browser profile may be open: {error}; quit that Chrome window and retry"
        ) from error
    if pid is not None:
        raise MaxProfileHeldError(
            f"Max's browser profile is open in another Chrome (pid {pid}), "
            "such as a sign-in window; quit that window and retry"
        )
