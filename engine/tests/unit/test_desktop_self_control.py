"""Self-control: refuse input to Max itself, not input while Max is in front.

Task 156 hard-denies input whose target is Max. Task 208: the owner types
to Max in its own window, so Max being frontmost brings the target forward
for the input, and the batch's focus restore puts Max back.
"""

from pathlib import Path
from typing import cast

import pytest

from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, Snapshot
from maxd.desktop.view import AxNode

_MAX = "dev.senoldogan.max"
_NOTES = "com.apple.Notes"


class _Frontmost:
    """The live front app, as FrontmostApp.frontmost_app reports it."""

    def __init__(self) -> None:
        self.front: _App | None = None

    def frontmost_app(self) -> "_App | None":
        return self.front


class _App:
    def __init__(self, bundle: str, pid: int, screen: _Frontmost, comes_forward: bool) -> None:
        self.bundle = bundle
        self.pid = pid
        self.screen = screen
        self.comes_forward = comes_forward
        self.activated = 0

    def bundleIdentifier(self) -> str:
        return self.bundle

    def localizedName(self) -> str:
        return self.bundle

    def processIdentifier(self) -> int:
        return self.pid

    def activateWithOptions_(self, options: int) -> bool:
        self.activated += 1
        if self.comes_forward:
            self.screen.front = self
        return self.comes_forward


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


class _NoWindowAX:
    """Fake AX: the target has no focused window (task 226)."""

    def AXUIElementCopyAttributeValue(
        self, element: object, name: str, options: object
    ) -> tuple[int, None]:
        return -25212, None  # kAXErrorNoValue


class _Desk:
    """Max (pid 5) and Notes (pid 7) running, with Max in front."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, notes_comes_forward: bool
    ) -> None:
        self.screen = _Frontmost()
        self.max = _App(_MAX, 5, self.screen, True)
        self.notes = _App(_NOTES, 7, self.screen, notes_comes_forward)
        self.screen.front = self.max
        self.node = AxNode("AXButton", 42, title="New Note")
        self.clicks: list[tuple[int, str | None]] = []
        self.driver = MacDriver(tmp_path)
        workspace = _WorkspaceClass([self.max, self.notes])
        monkeypatch.setattr(
            self.driver, "_interfaces", lambda: (_NoWindowAX(), None, None, workspace, self.screen)
        )
        monkeypatch.setattr(self.driver, "_pid", 7)
        monkeypatch.setattr(self.driver, "_elements", {42: (object(), self.node)})
        monkeypatch.setattr(self.driver, "_guard", self._guard)
        monkeypatch.setattr("maxd.desktop.mac.app_element", self._app_element)
        monkeypatch.setattr("maxd.desktop.mac.click", self._click)

    def _guard(self, ax: object, root: object, element: object, expected: AxNode) -> AxNode:
        return self.node

    def _app_element(self, ax: object, pid: int) -> object:
        return object()

    def _click(self, *args: object) -> None:
        front = self.screen.front
        self.clicks.append((cast(int, args[2]), front.bundle if front else None))

    def snapshot(self, app: str, pid: int) -> Snapshot:
        return Snapshot(app, pid, self.node, False)


def _click() -> Step:
    return Step(action="click", ref="a1")


def test_max_in_front_brings_the_target_forward_then_max_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _Desk(monkeypatch, tmp_path, True)
    prepared = desk.driver.prepare(desk.snapshot(_NOTES, 7), 42, _click())
    prepared.act()

    # The click went to Notes' pid, after Notes came forward.
    assert desk.clicks == [(7, _NOTES)]
    assert desk.notes.activated == 1
    assert prepared.identity.surface == _NOTES
    # The batch's restore (task 196) puts Max back in front, once.
    assert desk.driver.restore_focus() == _MAX
    assert desk.max.activated == 1
    assert desk.driver.restore_focus() is None


def test_input_approved_in_max_window_runs_after_max_came_forward(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Looked and prepared while Notes was in front; the owner then answered
    # the approval card in Max's window, so Max is in front at input time.
    desk = _Desk(monkeypatch, tmp_path, True)
    desk.screen.front = desk.notes
    prepared = desk.driver.prepare(desk.snapshot(_NOTES, 7), 42, _click())
    desk.screen.front = desk.max
    prepared.act()

    assert desk.clicks == [(7, _NOTES)]
    assert desk.driver.restore_focus() == _MAX


def test_a_focus_step_from_max_window_puts_max_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _Desk(monkeypatch, tmp_path, True)
    desk.driver.focus(_NOTES)
    assert desk.notes.activated == 1
    assert desk.driver.restore_focus() == _MAX


def test_a_target_that_will_not_come_forward_gets_no_input(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _Desk(monkeypatch, tmp_path, False)
    prepared = desk.driver.prepare(desk.snapshot(_NOTES, 7), 42, _click())
    with pytest.raises(DesktopError, match="could not be brought forward"):
        prepared.act()
    assert desk.clicks == []
    assert desk.driver.restore_focus() is None


def test_max_as_the_target_is_still_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _Desk(monkeypatch, tmp_path, True)
    for bundle in (_MAX, "dev.senoldogan.max.agent"):
        with pytest.raises(DesktopError, match="cannot control itself"):
            desk.driver.focus(bundle)

    # A snapshot of Max's own window, whether Max is in front or not.
    monkeypatch.setattr(desk.driver, "_pid", 5)
    for front in (desk.max, desk.notes):
        desk.screen.front = front
        with pytest.raises(DesktopError, match="cannot control itself"):
            desk.driver.prepare(desk.snapshot(_MAX, 5), 42, _click())

    # Refused by pid too: a target under the front Max's pid that reports
    # another bundle id.
    desk.screen.front = desk.max
    disguised = _App("test.disguised", 5, desk.screen, True)
    monkeypatch.setattr(
        desk.driver,
        "_interfaces",
        lambda: (None, None, None, _WorkspaceClass([disguised]), desk.screen),
    )
    with pytest.raises(DesktopError, match="cannot control itself"):
        desk.driver.prepare(desk.snapshot("test.disguised", 5), 42, _click())
    assert desk.clicks == []
    assert desk.notes.activated == 0
