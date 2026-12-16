"""Read the grants of the maxd process, without prompting or changing them."""

import sys
from dataclasses import dataclass
from importlib import import_module
from typing import Literal, Protocol, cast

from maxd.contacts import ContactGrant, ContactStore, ContactUnavailable
from maxd.desktop.stop_tap import Readiness

type Grant = Literal["granted", "denied"]
type AutomationGrant = Literal["granted", "denied", "not_asked"]
#: Calendar and Reminders, like Automation, can be never asked. Restricted
#: and write-only access read as denied: neither lets Max read.
type EventGrant = Literal["granted", "denied", "not_asked"]


class AccessibilityAPI(Protocol):
    def AXIsProcessTrusted(self) -> bool: ...


class RecordingAPI(Protocol):
    def CGPreflightScreenCaptureAccess(self) -> bool: ...


class PermissionsUnsupported(RuntimeError):
    """There are no macOS grants on this platform."""


@dataclass(frozen=True, slots=True)
class AutomationPermission:
    bundle_id: str
    status: AutomationGrant


@dataclass(frozen=True, slots=True)
class Permissions:
    accessibility: Grant
    screen_recording: Grant
    automation: tuple[AutomationPermission, ...]
    calendar: EventGrant
    reminders: EventGrant
    #: Full Disk Access lets Max read the Messages database (task 611).
    full_disk_access: Grant
    contacts: ContactGrant | None
    esc_stop: Readiness


#: The one app Max scripts through Apple Events: Messages, to send (task 611).
MESSAGES_BUNDLE_ID = "com.apple.MobileSMS"


def permission_report(
    accessibility: bool,
    screen_recording: bool,
    calendar: EventGrant,
    reminders: EventGrant,
    full_disk_access: Grant = "denied",
    messages_automation: AutomationGrant | None = None,
    contacts: ContactGrant | None = None,
) -> Permissions:
    """Map the preflight answers.

    The Messages Automation row is left out while its state cannot be read
    (Messages is not running), rather than shown as a guess.
    """
    automation = (
        (AutomationPermission(MESSAGES_BUNDLE_ID, messages_automation),)
        if messages_automation is not None
        else ()
    )
    return Permissions(
        "granted" if accessibility else "denied",
        "granted" if screen_recording else "denied",
        automation,
        calendar,
        reminders,
        full_disk_access,
        contacts,
        "unavailable",
    )


def event_grant(state: str) -> EventGrant:
    """An EventKit authorization state as a report grant."""
    if state == "granted":
        return "granted"
    if state == "not_asked":
        return "not_asked"
    return "denied"


def missing_desktop_grant(accessibility: bool, screen_recording: bool) -> str | None:
    if not accessibility:
        return (
            "Allow Accessibility for Max in System Settings → Privacy & Security → Accessibility."
        )
    if not screen_recording:
        return (
            "Allow Screen Recording for Max in "
            "System Settings → Privacy & Security → Screen & System Audio Recording."
        )
    return None


def read_permissions() -> Permissions:
    """The probes must run here, not in the app which displays the answer."""
    if sys.platform != "darwin":
        raise PermissionsUnsupported("Mac permissions are only available on macOS.")
    accessibility = cast(AccessibilityAPI, import_module("ApplicationServices"))
    recording = cast(RecordingAPI, import_module("Quartz"))
    # Imported here so this module stays importable off macOS; the probe
    # only reads the status, it never prompts.
    from maxd.calendar.adapter import authorization
    from maxd.messages.automation import messages_automation
    from maxd.messages.store import ChatDatabase

    try:
        contacts = ContactStore().authorization()
    except ContactUnavailable:
        contacts = None

    return permission_report(
        accessibility.AXIsProcessTrusted(),
        recording.CGPreflightScreenCaptureAccess(),
        event_grant(authorization("calendar")),
        event_grant(authorization("reminders")),
        ChatDatabase().access(),
        messages_automation(),
        contacts,
    )
