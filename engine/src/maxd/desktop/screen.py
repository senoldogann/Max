"""Check the GUI session without requesting Screen Recording."""

from typing import Protocol

from maxd.desktop.service import DesktopError


class DisplayAPI(Protocol):
    def CGSessionCopyCurrentDictionary(self) -> dict[str, object] | None: ...
    def CGMainDisplayID(self) -> int: ...
    def CGDisplayIsAsleep(self, display: int) -> bool: ...


def require_ready(display: DisplayAPI) -> None:
    session = display.CGSessionCopyCurrentDictionary()
    if session is None:
        raise DesktopError("No Mac desktop session is available.")
    if session.get("CGSSessionScreenIsLocked"):
        raise DesktopError("Unlock the Mac before using desktop controls.")
    if display.CGDisplayIsAsleep(display.CGMainDisplayID()):
        raise DesktopError("Wake the Mac display before using desktop controls.")
