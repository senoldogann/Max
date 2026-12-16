"""The permission logic has no dependencies on a live Mac."""

import sys

import pytest

from maxd.desktop.permissions import (
    event_grant,
    missing_desktop_grant,
    permission_report,
    read_permissions,
)
from maxd.desktop.screen import require_ready
from maxd.desktop.service import DesktopError


@pytest.mark.parametrize(
    ("access", "record"), [(True, True), (False, True), (True, False), (False, False)]
)
def test_mapping_for_both_grants(access: bool, record: bool) -> None:
    status = permission_report(access, record, "not_asked", "denied")
    assert status.accessibility == ("granted" if access else "denied")
    assert status.screen_recording == ("granted" if record else "denied")
    assert status.automation == ()
    assert status.calendar == "not_asked"
    assert status.reminders == "denied"
    message = missing_desktop_grant(access, record)
    if access and record:
        assert message is None
    else:
        assert message is not None and "System Settings → Privacy & Security →" in message
        assert message.endswith(
            "Accessibility." if not access else "Screen & System Audio Recording."
        )


class _Mac:
    def __init__(self, accessibility: bool, recording: bool, locked: bool) -> None:
        self.accessibility = accessibility
        self.recording = recording
        self.locked = locked

    def AXIsProcessTrusted(self) -> bool:
        return self.accessibility

    def CGPreflightScreenCaptureAccess(self) -> bool:
        return self.recording

    def CGSessionCopyCurrentDictionary(self) -> dict[str, object]:
        return {"CGSSessionScreenIsLocked": self.locked}

    def CGMainDisplayID(self) -> int:
        return 1

    def CGDisplayIsAsleep(self, display: int) -> bool:
        return False


def test_desktop_ready_checks_grants_and_keeps_lock_reason() -> None:
    with pytest.raises(DesktopError, match="Unlock the Mac"):
        require_ready(mac := _Mac(False, False, True), mac)
    with pytest.raises(DesktopError, match="Privacy & Security → Accessibility"):
        require_ready(mac := _Mac(False, True, False), mac)
    with pytest.raises(DesktopError, match="Screen & System Audio Recording"):
        require_ready(mac := _Mac(True, False, False), mac)
    require_ready(mac := _Mac(True, True, False), mac)


@pytest.mark.mac
@pytest.mark.skipif(sys.platform != "darwin", reason="requires the macOS permission probes")
def test_real_permissions_adapter_only_reads() -> None:
    status = read_permissions()
    assert status.accessibility in {"granted", "denied"}
    assert status.screen_recording in {"granted", "denied"}
    assert status.automation == ()
    assert status.calendar in {"granted", "denied", "not_asked"}
    assert status.reminders in {"granted", "denied", "not_asked"}


def test_event_grant_maps_every_authorization_state() -> None:
    assert event_grant("granted") == "granted"
    assert event_grant("not_asked") == "not_asked"
    assert event_grant("denied") == "denied"
    assert event_grant("restricted") == "denied"
    assert event_grant("write_only") == "denied"


def test_the_report_carries_full_disk_access_and_the_messages_automation_row() -> None:
    """Task 611: the apps show whether Max can read and send Messages."""
    from maxd.desktop.permissions import MESSAGES_BUNDLE_ID, AutomationPermission

    status = permission_report(True, True, "granted", "granted", "granted", "not_asked")
    assert status.full_disk_access == "granted"
    assert status.automation == (AutomationPermission(MESSAGES_BUNDLE_ID, "not_asked"),)
    unknown = permission_report(True, True, "granted", "granted", "denied", None)
    assert unknown.full_disk_access == "denied"
    assert unknown.automation == ()


@pytest.mark.parametrize(
    ("status", "state"),
    [(0, "granted"), (-1743, "denied"), (-1744, "not_asked"), (-600, None), (-50, None)],
)
def test_the_messages_automation_status_maps_without_guessing(
    status: int, state: str | None
) -> None:
    from maxd.messages.automation import automation_state, messages_automation

    assert automation_state(status) == state
    if sys.platform != "darwin":
        assert messages_automation() is None


def test_recording_refusal_names_the_app_in_settings() -> None:
    """Task 917: the owner sees Max, not the responsible launcher, under Screen Recording."""
    mac = _Mac(True, False, False)
    with pytest.raises(DesktopError) as caught:
        require_ready(mac, mac)
    assert str(caught.value) == (
        "Allow Screen Recording for Max in "
        "System Settings → Privacy & Security → Screen & System Audio Recording."
    )
