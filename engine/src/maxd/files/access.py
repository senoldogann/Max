"""File work that never hangs on a macOS privacy prompt.

A first read of Desktop, Documents, Downloads or a removable volume makes
macOS ask the owner whether Max may; until the owner answers, the read
blocks. Every blocking file call therefore runs in a worker thread under
:data:`ACCESS_TIMEOUT_SECONDS`, and a wait or a refusal comes back as
:class:`FileAccessBlocked`, naming the grant in System Settings. The
thread that waits on the prompt finishes on its own once the owner
answers; nothing it does reaches the model after the timeout.
"""

import asyncio
import errno
from collections.abc import Callable
from pathlib import Path

from maxd.files.paths import within

#: How long one blocking file call may take before it counts as waiting on a prompt.
ACCESS_TIMEOUT_SECONDS = 10.0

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
    """macOS is asking the owner, or has refused, a privacy grant for this path."""

    def __init__(self, path: Path, grant: str, waiting: bool) -> None:
        self.path = path
        self.grant = grant
        self.waiting = waiting
        state = "is waiting on" if waiting else "was refused"
        super().__init__(
            f"Opening {path} {state} macOS's permission for Max ({grant}). Ask the owner to "
            f"allow Max under System Settings > Privacy & Security > {_pane(grant)}, then "
            "try again. Do not retry before that."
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


async def off_loop[T](work: Callable[[], T], path: Path, home: Path) -> T:
    """``work()`` in a worker thread; a prompt wait or a privacy refusal raises.

    Any other ``OSError`` is raised as it is, for the caller to word.
    """
    try:
        async with asyncio.timeout(ACCESS_TIMEOUT_SECONDS):
            return await asyncio.to_thread(work)
    except TimeoutError as error:
        raise FileAccessBlocked(path, grant_for(path, home), True) from error
    except PermissionError as error:
        if error.errno in _PRIVACY_ERRORS:
            raise FileAccessBlocked(path, grant_for(path, home), False) from error
        raise
