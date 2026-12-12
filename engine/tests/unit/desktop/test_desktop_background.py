"""Unit tests: desktop control without taking the owner's focus (task 138).

Clicks and keys are posted to the target pid, so the app may sit behind the
owner's front app. Only a focus step activates, and the owner's app comes
back when that step's batch ends.
"""

from pathlib import Path
from typing import cast

import pytest

from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, Snapshot
from maxd.desktop.view import AxNode


class _App:
    def __init__(self, bundle: str, pid: int = 7, activates: bool = True) -> None:
        self.bundle = bundle
        self.pid = pid
        self.activates = activates
        self.activated = 0
        #: Where an accepted activation shows up; ``None`` means it never does.
        self.screen: _Frontmost | None = None

    def bundleIdentifier(self) -> str:
        return self.bundle

    def localizedName(self) -> str:
        return self.bundle

    def processIdentifier(self) -> int:
        return self.pid

    def activateWithOptions_(self, options: int) -> bool:
        self.activated += 1
        if self.activates and self.screen is not None:
            self.screen.activate(self)
        return self.activates


class _Workspace:
    def __init__(self, apps: list[_App]) -> None:
        self.apps = apps

    def runningApplications(self) -> list[_App]:
        return self.apps


class _WorkspaceClass:
    def __init__(self, apps: list[_App]) -> None:
        self.apps = apps

    def sharedWorkspace(self) -> _Workspace:
        return _Workspace(self.apps)


class _Frontmost:
    """The window server: an activation shows up only after ``lag`` reads."""

    def __init__(self, front: _App | None) -> None:
        self.front = front
        self.lag = 0
        self._pending: _App | None = None
        self._reads_left = 0

    def activate(self, app: _App) -> None:
        self._pending, self._reads_left = app, self.lag

    def frontmost_app(self) -> _App | None:
        if self._pending is not None:
            if self._reads_left == 0:
                self.front, self._pending = self._pending, None
            else:
                self._reads_left -= 1
        return self.front


def _on_screen(frontmost: _Frontmost, *apps: _App) -> None:
    for app in apps:
        app.screen = frontmost


class _NoWindowAX:
    """Fake AX: the target has no focused window (task 226)."""

    def AXUIElementCopyAttributeValue(
        self, element: object, name: str, options: object
    ) -> tuple[int, None]:
        return -25212, None  # kAXErrorNoValue


def _driver(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, apps: list[_App], front: _App | None
) -> MacDriver:
    driver = MacDriver(tmp_path)
    frontmost = _Frontmost(front)
    monkeypatch.setattr(
        driver,
        "_interfaces",
        lambda: (_NoWindowAX(), None, None, _WorkspaceClass(apps), frontmost),
    )
    return driver


def test_a_click_reaches_a_background_app_without_activating_anything(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor, other = _App("test.editor", pid=7), _App("test.other", pid=9)
    driver = _driver(monkeypatch, tmp_path, [editor], other)
    node = AxNode("AXButton", 42, title="Send")
    monkeypatch.setattr(driver, "_pid", 7)
    monkeypatch.setattr(driver, "_elements", {42: (object(), node)})

    def guard(*_args: object) -> AxNode:
        return node

    def app_element(*_args: object) -> object:
        return object()

    clicks: list[int] = []

    def click(*args: object) -> None:
        clicks.append(cast(int, args[2]))

    monkeypatch.setattr(driver, "_guard", guard)
    monkeypatch.setattr("maxd.desktop.mac.app_element", app_element)
    monkeypatch.setattr("maxd.desktop.mac.click", click)

    prepared = driver.prepare(
        Snapshot("test.editor", 7, node, False), 42, Step(action="click", ref="a1")
    )
    prepared.act()

    assert clicks == [7]
    assert prepared.identity.surface == "test.editor"
    assert editor.activated == 0
    assert other.activated == 0
    assert driver.restore_focus() is None


def test_a_target_that_quit_is_reported_as_changed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    driver = _driver(monkeypatch, tmp_path, [], _App("test.other", pid=9))
    monkeypatch.setattr(driver, "_pid", 7)
    with pytest.raises(DesktopError, match="changed while waiting"):
        driver.prepare(
            Snapshot("test.editor", 7, AxNode("AXButton", 42, title="Send"), False),
            42,
            Step(action="click", ref="a1"),
        )


def test_a_focus_step_puts_the_owners_app_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor, other = _App("test.editor", pid=7), _App("test.other", pid=9)
    frontmost = _Frontmost(editor)
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(
        driver,
        "_interfaces",
        lambda: (_NoWindowAX(), None, None, _WorkspaceClass([other]), frontmost),
    )

    _on_screen(frontmost, editor, other)
    # macOS shows the activation a few reads later, not at once.
    frontmost.lag = 3

    driver.focus("test.other")
    assert other.activated == 1
    assert frontmost.front is other
    assert driver.restore_focus() == "test.editor"
    assert frontmost.front is editor
    assert editor.activated == 1
    # A restored focus is remembered once, not on every later batch.
    assert driver.restore_focus() is None


def test_a_restore_that_cannot_activate_is_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor, other = _App("test.editor", pid=7, activates=False), _App("test.other", pid=9)
    frontmost = _Frontmost(editor)
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(
        driver,
        "_interfaces",
        lambda: (_NoWindowAX(), None, None, _WorkspaceClass([other]), frontmost),
    )

    _on_screen(frontmost, editor, other)

    driver.focus("test.other")
    with pytest.raises(DesktopError, match="could not be brought back"):
        driver.restore_focus()
    assert editor.activated == 1


def test_focus_stays_where_the_owner_put_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor, other, third = (
        _App("test.editor", pid=7),
        _App("test.other", pid=9),
        _App("test.third", pid=11),
    )
    frontmost = _Frontmost(editor)
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(
        driver,
        "_interfaces",
        lambda: (_NoWindowAX(), None, None, _WorkspaceClass([other]), frontmost),
    )

    _on_screen(frontmost, other)

    driver.focus("test.other")
    # The owner switched to another app before the batch ended.
    frontmost.front = third
    assert driver.restore_focus() is None
    assert editor.activated == 0


def test_a_focus_macos_never_shows_fails_and_restores_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor, other = _App("test.editor", pid=7), _App("test.other", pid=9)
    # The activation call returns success, but the owner's app stays in front.
    frontmost = _Frontmost(editor)
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(
        driver,
        "_interfaces",
        lambda: (_NoWindowAX(), None, None, _WorkspaceClass([other]), frontmost),
    )
    monkeypatch.setattr("maxd.desktop.mac.FOCUS_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr("maxd.desktop.mac.FOCUS_POLL_SECONDS", 0.005)

    with pytest.raises(DesktopError, match=r"test\.other did not come to the front"):
        driver.focus("test.other")
    assert other.activated == 1
    # Nothing moved, so nothing is put back and no focus is claimed.
    assert driver.restore_focus() is None
    assert editor.activated == 0


def test_a_restore_macos_never_shows_is_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor, other = _App("test.editor", pid=7), _App("test.other", pid=9)
    frontmost = _Frontmost(editor)
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(
        driver,
        "_interfaces",
        lambda: (_NoWindowAX(), None, None, _WorkspaceClass([other]), frontmost),
    )
    monkeypatch.setattr("maxd.desktop.mac.FOCUS_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr("maxd.desktop.mac.FOCUS_POLL_SECONDS", 0.005)
    _on_screen(frontmost, other)  # the owner's app accepts activation but never shows

    driver.focus("test.other")
    with pytest.raises(DesktopError, match="could not be brought back"):
        driver.restore_focus()
    assert editor.activated == 1
