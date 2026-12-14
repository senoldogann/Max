"""Task 563: the hosted TextEdit smoke reported a dialog while focus settled."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from time import monotonic

import pytest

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
        self.keys: list[int] = []

    def AXUIElementCreateApplication(self, pid: int) -> object:
        assert pid == 7
        return self.app

    def AXUIElementSetMessagingTimeout(self, _element: object, _seconds: float) -> int:
        return 0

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
            }.get(name)
        if element is self.editor:
            return 0, {
                "AXRole": "AXTextArea",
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


def _act(driver: MacDriver, live: Callable[[], bool] | None = None) -> None:
    async def run() -> None:
        service = DesktopService(driver, monotonic)
        try:
            view = await service.look("test.editor", None)
            assert "[a1]" in view
            step = Step(action="type", ref="a1", text="Hello")
            await service.apply_checked(service.resolve(step, None), step, live)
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
    monkeypatch.setattr("maxd.desktop.mac.keyboard", ax.keyboard)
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


def test_a_real_dialog_is_still_refused(
    monkeypatch: pytest.MonkeyPatch, desktop: tuple[EditorAX, MacDriver]
) -> None:
    """Task 563: a genuine dialog must still stop the first native input."""
    ax, driver = desktop
    ax.focused_window = ax.window
    ax.window_subrole = "AXDialog"
    sleeps: list[float] = []
    _fake_wait(monkeypatch, sleeps.append)

    with pytest.raises(DesktopError, match="Handle the Mac dialog yourself"):
        _act(driver)

    assert not sleeps
    assert not ax.keys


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
