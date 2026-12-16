"""Small, lazy adapter for deliberate access to Mac plain-text pasteboard data."""

from collections.abc import Callable
from importlib import import_module
from threading import Lock
from typing import Protocol, cast

from maxd.desktop.service import DesktopError

CLIPBOARD_LIMIT = 4_000


class Pasteboard(Protocol):
    def changeCount(self) -> int: ...
    def stringForType_(self, kind: str) -> str | None: ...
    def clearContents(self) -> int: ...
    def setString_forType_(self, text: str, kind: str) -> bool: ...


def _general() -> tuple[Pasteboard, str]:
    try:
        kit = import_module("AppKit")
        return cast(Pasteboard, kit.NSPasteboard.generalPasteboard()), cast(
            str, kit.NSPasteboardTypeString
        )
    except (ImportError, AttributeError) as error:
        raise DesktopError("The Mac pasteboard is unavailable.") from error


class MacClipboard:
    def __init__(self, board: Callable[[], tuple[Pasteboard, str]] = _general) -> None:
        self._board = board
        self._lock = Lock()

    def generation(self) -> int:
        with self._lock:
            board, _kind = self._board()
            return board.changeCount()

    def read_text(self, live: Callable[[], bool]) -> str | None:
        with self._lock:
            board, kind = self._board()
            if not live():
                raise DesktopError("Clipboard access is no longer approved.")
            return board.stringForType_(kind)

    def write_text(self, text: str, generation: int, live: Callable[[], bool]) -> None:
        with self._lock:
            board, kind = self._board()
            if not live():
                raise DesktopError("Clipboard access is no longer approved.")
            # This refuses a copy observed after the request, not an atomic
            # compare-and-swap. It is an explicit replacement, never a restore.
            if board.changeCount() != generation:
                raise DesktopError("The clipboard changed. No replacement was attempted.")
            board.clearContents()
            if not board.setString_forType_(text, kind):
                raise DesktopError("The Mac did not confirm the clipboard replacement.")
