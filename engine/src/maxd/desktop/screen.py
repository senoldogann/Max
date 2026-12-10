"""Check the GUI session without requesting Screen Recording."""

import sys
from importlib import import_module
from typing import Protocol, cast

from maxd.desktop.permissions import AccessibilityAPI, RecordingAPI, missing_desktop_grant
from maxd.desktop.service import DesktopError


class DisplayAPI(RecordingAPI, Protocol):
    def CGSessionCopyCurrentDictionary(self) -> dict[str, object] | None: ...
    def CGMainDisplayID(self) -> int: ...
    def CGDisplayIsAsleep(self, display: int) -> bool: ...


def require_ready(display: DisplayAPI, accessibility: AccessibilityAPI) -> None:
    session = display.CGSessionCopyCurrentDictionary()
    if session is None:
        raise DesktopError("No Mac desktop session is available.")
    if session.get("CGSSessionScreenIsLocked"):
        raise DesktopError("Unlock the Mac before using desktop controls.")
    if display.CGDisplayIsAsleep(display.CGMainDisplayID()):
        raise DesktopError("Wake the Mac display before using desktop controls.")
    missing = missing_desktop_grant(
        accessibility.AXIsProcessTrusted(), display.CGPreflightScreenCaptureAccess()
    )
    if missing is not None:
        raise DesktopError(missing)


def require_desktop_ready() -> None:
    """Check readiness for an unattended desktop run, without asking for grants."""
    if sys.platform != "darwin":
        raise DesktopError("Desktop work requires an available Mac display.")
    try:
        display = cast(DisplayAPI, import_module("Quartz"))
        accessibility = cast(AccessibilityAPI, import_module("ApplicationServices"))
        require_ready(display, accessibility)
    except (ImportError, AttributeError):
        raise DesktopError("Mac display support is not installed.") from None
