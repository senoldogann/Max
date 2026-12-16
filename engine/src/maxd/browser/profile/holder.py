"""Who holds a Chrome profile: the ``SingletonLock`` pid, read only.

Chrome points the lock symlink at ``<hostname>-<pid>`` while it runs
on a profile. The import and the sign-in window refuse while a live
pid holds either profile, and the runs' session refuses to launch
over a held one; a lock that cannot be read proves nothing, so it
refuses too.
"""

import os
from pathlib import Path

from maxd.browser.profile.errors import (
    ChromeRunningError,
    CookieImportError,
    MaxProfileHeldError,
)

SINGLETON_LOCK_NAME = "SingletonLock"


def _lock_pid(user_data_dir: Path) -> int | None:
    """The pid a ``SingletonLock`` symlink points at, if it can be read.

    ``None`` means no lock; a lock whose pid cannot be parsed raises
    :class:`CookieImportError`, as it cannot prove Chrome quit.
    """
    lock = user_data_dir / SINGLETON_LOCK_NAME
    if not lock.is_symlink():
        if lock.exists():
            raise CookieImportError("SingletonLock is not a symlink; its owner is unknown")
        return None
    target = os.readlink(lock)
    _, separator, tail = target.rpartition("-")
    pid_text = tail if separator else target
    if not pid_text.isdigit():
        raise CookieImportError("SingletonLock does not name a pid; its owner is unknown")
    return int(pid_text)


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
    pid = _lock_pid(user_data_dir)
    return pid if pid is not None and _pid_is_live(pid) else None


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
