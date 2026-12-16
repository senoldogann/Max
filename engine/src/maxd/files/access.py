"""File work that never hangs on a macOS privacy prompt.

A first read of Desktop, Documents, Downloads or a removable volume makes
macOS ask the owner whether Max may; until the owner answers, the read
blocks. Every blocking file call therefore runs on the file tools' own
small pool under :data:`ACCESS_TIMEOUT_SECONDS`, and a wait or a refusal
comes back as :class:`FileAccessBlocked`, naming the grant in System
Settings. The thread that waits on the prompt finishes on its own once the
owner answers; its call's guard (:mod:`maxd.files.guard`) is cancelled at
the timeout, so no change it would make takes effect after that.
"""

import asyncio
import errno
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from maxd.files.guard import CallGuard
from maxd.files.paths import within

#: How long one blocking file call may take before it counts as waiting on a prompt.
ACCESS_TIMEOUT_SECONDS = 10.0
#: Threads in the file tools' own pool.
ACCESS_WORKERS = 4

#: Home folders macOS guards with their own Files and Folders grant.
_GUARDED_HOME: tuple[tuple[str, str], ...] = (
    ("Desktop", "Desktop Folder"),
    ("Documents", "Documents Folder"),
    ("Downloads", "Downloads Folder"),
    ("Library/Mobile Documents", "iCloud Drive"),
)
_FULL_DISK = "Full Disk Access"
#: The errors macOS's privacy layer gives a refused read or write.
_PRIVACY_ERRORS: frozenset[int] = frozenset({errno.EPERM})


class FileAccessBlocked(Exception):
    """macOS is asking the owner, or has refused, a privacy grant for this path.

    ``started`` is True only when a change had already begun when the wait
    was given up: then it may still complete once the owner answers.
    """

    def __init__(self, path: Path, grant: str, waiting: bool, started: bool) -> None:
        self.path = path
        self.grant = grant
        self.waiting = waiting
        self.started = started
        state = "is waiting on" if waiting else "was refused"
        if started:
            outcome = (
                " The change had already started and may still complete once the owner "
                "answers; read the path with file_read before trying again."
            )
        elif waiting:
            outcome = (
                " Max stopped waiting: nothing from this call was changed, and nothing will be."
            )
        else:
            outcome = ""
        super().__init__(
            f"Opening {path} {state} macOS's permission for Max ({grant}).{outcome} Ask the "
            f"owner to allow Max under System Settings > Privacy & Security > {_pane(grant)}, "
            "then try again. Do not retry before that."
        )


def _pane(grant: str) -> str:
    return _FULL_DISK if grant == _FULL_DISK else f"Files and Folders > {grant}"


def grant_for(path: Path, home: Path) -> str:
    """The grant macOS asks for before Max may open ``path``."""
    for folder, grant in _GUARDED_HOME:
        if within(path, home / folder):
            return grant
    if within(path, Path("/Volumes")):
        return "Removable Volumes"
    return _FULL_DISK


class FileAccess:
    """A small thread pool of the file tools' own, under a timeout per call.

    Not the loop's default executor: a call parked on a privacy prompt keeps
    its thread until the owner answers, and must not starve the store and
    desktop work that share the default one. A call that waits on a full
    pool times out like any other and, cancelled, never runs a step.
    """

    def __init__(self, workers: int, timeout_seconds: float, home: Path) -> None:
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="maxd-files")
        self._timeout = timeout_seconds
        self._home = home

    @classmethod
    def on_this_mac(cls, home: Path) -> "FileAccess":
        return cls(ACCESS_WORKERS, ACCESS_TIMEOUT_SECONDS, home)

    async def run[T](self, work: Callable[[CallGuard], T], path: Path) -> T:
        """``work(guard)`` in the pool; a prompt wait or a privacy refusal raises.

        At the timeout the guard is cancelled before this raises, so no
        mutating step of ``work`` runs after the model is told. Any other
        ``OSError`` is raised as it is, for the caller to word.
        """
        guard = CallGuard()
        future = asyncio.get_running_loop().run_in_executor(self._pool, work, guard)
        try:
            async with asyncio.timeout(self._timeout):
                return await future
        except TimeoutError as error:
            started = guard.cancel()
            raise FileAccessBlocked(path, grant_for(path, self._home), True, started) from error
        except PermissionError as error:
            if error.errno in _PRIVACY_ERRORS:
                raise FileAccessBlocked(path, grant_for(path, self._home), False, False) from error
            raise
