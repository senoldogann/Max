"""Move a file or folder to the owner's Trash: the only delete the file tools have."""

import sys
from importlib import import_module
from pathlib import Path
from typing import Protocol, cast


class TrashFailed(OSError):
    """macOS did not move the item to the Trash; the message is its own."""


class Trasher(Protocol):
    def trash(self, path: Path) -> Path:
        """Move ``path`` to the Trash and return where it went. Blocking."""
        ...


class _NsUrl(Protocol):
    def path(self) -> str: ...


class _NsUrlClass(Protocol):
    def fileURLWithPath_(self, path: str) -> _NsUrl: ...


class _NsError(Protocol):
    def localizedDescription(self) -> str: ...


class _NsFileManager(Protocol):
    def trashItemAtURL_resultingItemURL_error_(
        self, url: _NsUrl, resulting: None, error: None
    ) -> tuple[bool, _NsUrl | None, _NsError | None]: ...


class _NsFileManagerClass(Protocol):
    def defaultManager(self) -> _NsFileManager: ...


class _Foundation(Protocol):
    NSURL: _NsUrlClass
    NSFileManager: _NsFileManagerClass


#: The kernel's root alias that follows no link anywhere on the path.
NO_FOLLOW_ROOT = "/.nofollow"


class MacTrash:
    """``NSFileManager.trashItemAtURL``: the Finder's Move to Trash, undoable from the Trash.

    The path is given under ``/.nofollow``, so a link anywhere on it (one
    swapped into a folder's place after the held-folder check) makes the
    move fail instead of being followed into a refused place. The Finder's
    Put Back still works.
    """

    def trash(self, path: Path) -> Path:
        if sys.platform != "darwin":
            raise TrashFailed("the Trash is only reachable on macOS")
        foundation = cast(_Foundation, import_module("Foundation"))
        manager = foundation.NSFileManager.defaultManager()
        url = foundation.NSURL.fileURLWithPath_(NO_FOLLOW_ROOT + str(path))
        moved, resulting, error = manager.trashItemAtURL_resultingItemURL_error_(url, None, None)
        if not moved or resulting is None:
            detail = str(error.localizedDescription()) if error is not None else "no reason given"
            raise TrashFailed(f"macOS did not move it to the Trash: {detail}")
        return Path(str(resulting.path()))
