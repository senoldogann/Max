"""Ask macOS for one grant, from Mac setup (task 857).

Each kind calls the native registration or prompt API, so clicking to
grant either shows the system prompt or registers MaxAgent in that
System Settings pane for the owner to flip. The route that calls this
is Mac-local only; a paired phone must not raise a dialog on the Mac.
"""

import sys
from importlib import import_module
from typing import Literal, Protocol, cast

from maxd.calendar.adapter import request_access as calendar_request_access
from maxd.contacts import ContactStore
from maxd.desktop.permissions import MESSAGES_BUNDLE_ID
from maxd.messages.automation import automation_permission

PermissionKind = Literal[
    "accessibility",
    "screen_recording",
    "input_monitoring",
    "contacts",
    "calendar",
    "reminders",
    "automation",
]


class PermissionRequestUnavailable(RuntimeError):
    """There are no macOS grants to ask for on this platform."""


class AccessibilityAPI(Protocol):
    kAXTrustedCheckOptionPrompt: str

    def AXIsProcessTrustedWithOptions(self, options: dict[str, bool]) -> bool: ...


class RecordingAPI(Protocol):
    def CGRequestScreenCaptureAccess(self) -> bool: ...
    def CGRequestListenEventAccess(self) -> bool: ...


def prompt_accessibility(api: AccessibilityAPI) -> bool:
    """Register MaxAgent in the Accessibility pane, prompting if new."""
    return api.AXIsProcessTrustedWithOptions({api.kAXTrustedCheckOptionPrompt: True})


def prompt_screen_recording(api: RecordingAPI) -> bool:
    """Register MaxAgent in the Screen Recording pane, prompting if new."""
    return api.CGRequestScreenCaptureAccess()


def prompt_input_monitoring(api: RecordingAPI) -> bool:
    """Register MaxAgent in the Input Monitoring pane, prompting if new."""
    return api.CGRequestListenEventAccess()


def request_permission(kind: PermissionKind, bundle_id: str | None = None) -> None:
    """Ask for one grant; the caller re-reads the report afterwards.

    ``bundle_id`` names the Automation target and defaults to Messages,
    the one app Max scripts. It is ignored for the other kinds; the
    route refuses it there so a client bug is not silently dropped.
    """
    if sys.platform != "darwin":
        raise PermissionRequestUnavailable("Mac permission requests are only available on macOS.")
    match kind:
        case "accessibility":
            prompt_accessibility(cast(AccessibilityAPI, import_module("ApplicationServices")))
        case "screen_recording":
            prompt_screen_recording(cast(RecordingAPI, import_module("Quartz")))
        case "input_monitoring":
            prompt_input_monitoring(cast(RecordingAPI, import_module("Quartz")))
        case "contacts":
            ContactStore().request_access()
        case "calendar" | "reminders":
            calendar_request_access(kind)
        case "automation":
            automation_permission(bundle_id or MESSAGES_BUNDLE_ID, ask=True)
