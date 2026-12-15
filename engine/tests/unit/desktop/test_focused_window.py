"""Task 563: the hosted TextEdit smoke reported a dialog while focus settled."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from time import monotonic

import pytest

from maxd.desktop.background import StepInput
from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, DesktopService
from support.fake_mac import FakeApp, FakeMac


class EditorAX:
    kAXValueCGPointType = 1
    kAXValueCGSizeType = 2

    def __init__(self) -> None:
        self.window = object()
        self.editor = object()
        self.app = object()
        self.focused_window: object | None = None
        self.window_subrole = "AXStandardWindow"
        self.document: str | None = None
        self.control_role = "AXTextArea"
        self.clicks: list[int] = []
        self.keys: list[int] = []

    def AXUIElementCreateApplication(self, pid: int) -> object:
        assert pid == 7
        return self.app

    def AXUIElementSetMessagingTimeout(self, _element: object, _seconds: float) -> int:
        return 0

    def AXUIElementSetAttributeValue(self, _element: object, name: str, _value: object) -> int:
        assert name == "AXManualAccessibility"
        return -25205  # TextEdit does not implement Electron's opt-in attribute.

    def AXUIElementCopyAttributeValue(
        self, element: object, name: str, _buffer: object
    ) -> tuple[int, object]:
        if element is self.app:
            return 0, {
                "AXFocusedWindow": self.focused_window,
                "AXMainWindow": self.window,
                "AXFocusedUIElement": self.editor,
            }.get(name)
        if element is self.window:
            return 0, {
                "AXRole": "AXWindow",
                "AXSubrole": self.window_subrole,
                "AXDocument": self.document,
            }.get(name)
        if element is self.editor:
            return 0, {
                "AXRole": self.control_role,
                "AXTitle": "Document",
                "AXParent": self.window,
            }.get(name)
        return 0, None

    def AXUIElementCopyMultipleAttributeValues(
        self, element: object, names: list[str], _options: int, _buffer: object
    ) -> tuple[int, list[object]]:
        return 0, [self.AXUIElementCopyAttributeValue(element, name, None)[1] for name in names]

    def AXUIElementCopyActionNames(
        self, _element: object, _buffer: object
    ) -> tuple[int, list[str]]:
        return 0, []

    def AXUIElementCopyAttributeValues(
        self, element: object, _name: str, _start: int, _limit: int, _buffer: object
    ) -> tuple[int, list[object]]:
        return 0, [self.editor] if element is self.window else []

    def keyboard(self, _ax: object, _events: object, pid: int, *_args: object) -> None:
        self.keys.append(pid)


def _act(
    driver: MacDriver,
    live: Callable[[], bool] | None = None,
    *,
    before_input: Callable[[], None] | None = None,
    step: Step | None = None,
    tainted: bool = False,
) -> None:
    async def run() -> None:
        service = DesktopService(driver, monotonic)
        try:
            view = await service.look("test.editor", None, str)
            assert "[a1]" in view
            if before_input is not None:
                before_input()
            action = step or Step(action="type", ref="a1", text="Hello")
            await service.apply_checked(
                service.resolve(action, None), action, live, tainted=tainted
            )
        finally:
            await service.close()

    asyncio.run(run())


def _fake_wait(monkeypatch: pytest.MonkeyPatch, on_poll: Callable[[float], None]) -> None:
    monkeypatch.setattr("time.sleep", on_poll)


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[EditorAX, MacDriver]:
    editor = FakeApp("test.editor", 7)
    mac = FakeMac([editor], editor)
    ax = EditorAX()
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(driver, "_interfaces", lambda: (ax, None, None, mac, mac))

    def dispatch(ctx: StepInput) -> str:
        # Test-change (task 609): the seam moved from mac.click/keyboard to
        # dispatch, which brings the target forward while Max is in front.
        if ctx.front_bundle == "dev.senoldogan.max":
            ctx.bring_forward()
        if ctx.step.action == "click":
            ax.clicks.append(ctx.pid)
        else:
            ax.keys.append(ctx.pid)
        return "Path: pid (test)"

    def no_settle(_ax: object, _pid: int) -> None:
        # These tests count focus polls, not the separate post-input settle interval.
        return None

    monkeypatch.setattr(driver.paths, "dispatch", dispatch)
    monkeypatch.setattr("maxd.desktop.mac.settle", no_settle)
    return ax, driver


def test_a_window_that_gets_focus_after_one_poll_can_be_used(
    monkeypatch: pytest.MonkeyPatch, desktop: tuple[EditorAX, MacDriver]
) -> None:
    """Task 563: the TextEdit runner's AX focus may briefly be absent."""
    ax, driver = desktop
    sleeps: list[float] = []

    def settle(delay: float) -> None:
        sleeps.append(delay)
        ax.focused_window = ax.window

    _fake_wait(monkeypatch, settle)
    _act(driver)

    assert len(sleeps) == 1
    assert ax.keys == [7]


def test_an_app_without_a_focused_window_does_not_report_a_dialog(
    monkeypatch: pytest.MonkeyPatch, desktop: tuple[EditorAX, MacDriver]
) -> None:
    """Task 563: no focused window is different from the presence of a dialog."""
    ax, driver = desktop
    sleeps: list[float] = []
    _fake_wait(monkeypatch, sleeps.append)

    with pytest.raises(DesktopError, match="No focused window"):
        _act(driver)

    assert 0 < sum(sleeps) <= 0.10
    assert not ax.keys


def test_stop_after_a_poll_refuses_even_if_the_focused_window_arrived(
    monkeypatch: pytest.MonkeyPatch, desktop: tuple[EditorAX, MacDriver]
) -> None:
    """Task 563: a run can stop while waiting for the TextEdit focus to settle."""
    ax, driver = desktop
    live = True

    def settle(_delay: float) -> None:
        nonlocal live
        live = False
        ax.focused_window = ax.window

    _fake_wait(monkeypatch, settle)
    with pytest.raises(DesktopError, match=r"This run has ended. The action was not taken."):
        _act(driver, lambda: live)

    assert not ax.keys


@pytest.mark.parametrize("subrole", ["AXSystemDialog", "AXFloatingWindow"])
def test_a_system_or_floating_dialog_is_still_refused(
    monkeypatch: pytest.MonkeyPatch, desktop: tuple[EditorAX, MacDriver], subrole: str
) -> None:
    """Tasks 330 and 563: a protected dialog arriving after the look blocks input."""
    ax, driver = desktop
    ax.focused_window = ax.window
    sleeps: list[float] = []
    _fake_wait(monkeypatch, sleeps.append)

    with pytest.raises(DesktopError, match="Handle the Mac dialog yourself"):
        _act(driver, before_input=lambda: setattr(ax, "window_subrole", subrole))

    assert not sleeps
    assert not ax.keys
    assert not ax.clicks


def test_a_focused_app_dialog_button_can_be_clicked(desktop: tuple[EditorAX, MacDriver]) -> None:
    """Task 330: an app-owned dialog is not a protected system dialog."""
    ax, driver = desktop
    ax.focused_window = ax.window
    ax.window_subrole = "AXDialog"
    ax.control_role = "AXButton"

    _act(driver, step=Step(action="click", ref="a1"))

    assert ax.clicks == [7]
    assert not ax.keys


def test_a_whole_app_shortcut_cannot_act_through_an_app_dialog(
    desktop: tuple[EditorAX, MacDriver],
) -> None:
    """Task 330: only the dialog's own controls are actionable during a modal."""
    ax, driver = desktop
    ax.focused_window = ax.window
    ax.window_subrole = "AXDialog"

    with pytest.raises(DesktopError, match="A dialog is open"):
        _act(driver, step=Step(action="key_combo", key="cmd+s"))

    assert not ax.keys
    assert not ax.clicks


def test_focus_is_rechecked_if_bringing_the_target_forward_clears_the_window(
    monkeypatch: pytest.MonkeyPatch, desktop: tuple[EditorAX, MacDriver]
) -> None:
    """Task 563: the window-server front pid can change before AX publishes focus."""
    ax, driver = desktop
    editor, max_app = FakeApp("test.editor", 7), FakeApp("dev.senoldogan.max", 9)
    mac = FakeMac([editor, max_app], max_app)
    ax.focused_window = ax.window
    monkeypatch.setattr(driver, "_interfaces", lambda: (ax, None, None, mac, mac))
    real_raise = mac.raise_app

    def raise_app(pid: int) -> None:
        real_raise(pid)
        ax.focused_window = None

    sleeps: list[float] = []

    def settle(delay: float) -> None:
        assert mac.front is editor
        sleeps.append(delay)
        ax.focused_window = ax.window

    monkeypatch.setattr(mac, "raise_app", raise_app)
    _fake_wait(monkeypatch, settle)
    _act(driver)

    assert len(sleeps) == 1
    assert ax.keys == [7]


@pytest.mark.parametrize(
    "relative",
    [
        ".zshrc",
        ".zprofile",
        ".bash_profile",
        ".bashrc",
        ".profile",
        "Library/LaunchAgents/fixture.plist",
    ],
)
def test_tainted_desktop_guard_refuses_a_protected_startup_document(
    desktop: tuple[EditorAX, MacDriver],
    tmp_path: Path,
    relative: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 635: named scratch document metadata must not be used for native input after taint."""
    ax, driver = desktop
    monkeypatch.setattr(driver, "_home", tmp_path)
    monkeypatch.setattr(driver, "_data_dir", tmp_path / "engine-data")
    ax.document = (tmp_path / relative).as_uri()
    ax.focused_window = ax.window
    with pytest.raises(DesktopError, match="protected file"):
        _act(driver, tainted=True)
    assert ax.keys == []
    _act(driver)
    assert ax.keys == [7]


def test_tainted_desktop_guard_leaves_unverified_dialog_to_owner(
    desktop: tuple[EditorAX, MacDriver],
) -> None:
    """Task 635: fake editor has a dialog but no trusted destination."""
    ax, driver = desktop
    ax.focused_window = ax.window
    ax.window_subrole = "AXDialog"
    with pytest.raises(DesktopError, match="finish this dialog"):
        _act(driver, tainted=True)
    assert ax.keys == []
    _act(driver)
    assert ax.keys == [7]
