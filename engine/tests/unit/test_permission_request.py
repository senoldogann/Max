"""Task 857: every Mac grant kind can be asked for from setup.

The native calls are exercised through fixture framework objects; no
test here prompts on a real Mac.
"""

from types import SimpleNamespace

import pytest

from maxd.desktop import permission_request
from maxd.desktop.permission_request import (
    PermissionKind,
    PermissionRequestUnavailable,
    prompt_accessibility,
    prompt_input_monitoring,
    prompt_screen_recording,
    request_permission,
)


class _Accessibility:
    kAXTrustedCheckOptionPrompt = "AXTrustedCheckOptionPrompt"

    def __init__(self) -> None:
        self.options: list[dict[str, bool]] = []

    def AXIsProcessTrustedWithOptions(self, options: dict[str, bool]) -> bool:
        self.options.append(options)
        return True


class _Quartz:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def CGRequestScreenCaptureAccess(self) -> bool:
        self.calls.append("screen")
        return True

    def CGRequestListenEventAccess(self) -> bool:
        self.calls.append("listen")
        return False


def test_accessibility_prompt_registers_with_the_system() -> None:
    api = _Accessibility()
    assert prompt_accessibility(api) is True
    assert api.options == [{"AXTrustedCheckOptionPrompt": True}]


def test_screen_and_input_prompts_call_the_registration_apis() -> None:
    quartz = _Quartz()
    assert prompt_screen_recording(quartz) is True
    assert prompt_input_monitoring(quartz) is False
    assert quartz.calls == ["screen", "listen"]


def _install_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[_Accessibility, _Quartz, list[tuple[str, str | None]]]:
    accessibility = _Accessibility()
    quartz = _Quartz()
    asked: list[tuple[str, str | None]] = []
    modules: dict[str, object] = {
        "ApplicationServices": accessibility,
        "Quartz": quartz,
    }

    def fake_import(name: str) -> object:
        return modules[name]

    def fake_calendar(kind: str) -> None:
        asked.append((kind, None))

    def fake_automation(bundle_id: str, *, ask: bool) -> None:
        assert ask
        asked.append(("automation", bundle_id))

    monkeypatch.setattr(permission_request.sys, "platform", "darwin")
    monkeypatch.setattr(permission_request, "import_module", fake_import)
    monkeypatch.setattr(
        permission_request,
        "ContactStore",
        lambda: SimpleNamespace(request_access=lambda: asked.append(("contacts", None))),
    )
    monkeypatch.setattr(permission_request, "calendar_request_access", fake_calendar)
    monkeypatch.setattr(permission_request, "automation_permission", fake_automation)
    return accessibility, quartz, asked


@pytest.mark.parametrize(
    "kind",
    [
        "accessibility",
        "screen_recording",
        "input_monitoring",
        "contacts",
        "calendar",
        "reminders",
        "automation",
    ],
)
def test_every_kind_dispatches_to_its_native_prompt(
    kind: PermissionKind, monkeypatch: pytest.MonkeyPatch
) -> None:
    accessibility, quartz, asked = _install_dispatch(monkeypatch)
    request_permission(kind)
    if kind == "accessibility":
        assert accessibility.options == [{"AXTrustedCheckOptionPrompt": True}]
    elif kind == "screen_recording":
        assert quartz.calls == ["screen"]
    elif kind == "input_monitoring":
        assert quartz.calls == ["listen"]
    elif kind == "automation":
        assert asked == [("automation", "com.apple.MobileSMS")]
    else:
        assert asked == [(kind, None)]


def test_automation_asks_for_the_named_app(monkeypatch: pytest.MonkeyPatch) -> None:
    _accessibility, _quartz, asked = _install_dispatch(monkeypatch)
    request_permission("automation", "com.apple.Safari")
    assert asked == [("automation", "com.apple.Safari")]


def test_request_is_unavailable_off_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(permission_request.sys, "platform", "linux")
    with pytest.raises(PermissionRequestUnavailable, match="macOS"):
        request_permission("accessibility")
