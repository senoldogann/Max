"""Self-control: refuse input to Max itself, not input while Max is in front.

Task 156 hard-denies input whose target is Max. Task 208: the owner types
to Max in its own window, so Max being frontmost brings the target forward
for the input, and the batch's focus restore puts Max back.
"""

from pathlib import Path

import pytest

from maxd.desktop.background import StepInput
from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, Snapshot
from maxd.desktop.view import AxNode
from support.fake_mac import FakeApp, FakeMac, NoWindowAX

_MAX = "dev.senoldogan.max"
_NOTES = "com.apple.Notes"


class _Desk:
    """Max (pid 5) and Notes (pid 7) running, with Max in front."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, notes_comes_forward: bool
    ) -> None:
        self.max = FakeApp(_MAX, 5)
        self.notes = FakeApp(_NOTES, 7, notes_comes_forward, notes_comes_forward)
        self.screen = FakeMac([self.max, self.notes], self.max)
        self.node = AxNode("AXButton", 42, title="New Note")
        self.clicks: list[tuple[int, str | None]] = []
        self.driver = MacDriver(tmp_path)
        monkeypatch.setattr(
            self.driver, "_interfaces", lambda: (NoWindowAX(), None, None, self.screen, self.screen)
        )
        monkeypatch.setattr("maxd.desktop.mac.FOCUS_SETTLE_SECONDS", 0.05)
        monkeypatch.setattr("maxd.desktop.launch.FOCUS_POLL_SECONDS", 0.005)
        monkeypatch.setattr(self.driver, "_pid", 7)
        monkeypatch.setattr(self.driver, "_elements", {42: (object(), self.node)})
        monkeypatch.setattr("maxd.desktop.mac.guard_control", self._guard)
        monkeypatch.setattr("maxd.desktop.mac.settle", self._settle)
        monkeypatch.setattr("maxd.desktop.mac.app_element", self._app_element)
        monkeypatch.setattr(self.driver.paths, "dispatch", self._dispatch)

    def _guard(self, *_args: object, tainted: bool = False) -> AxNode:
        assert not tainted
        return self.node

    def _settle(self, ax: object, pid: int) -> None:
        return None

    def _app_element(self, ax: object, pid: int) -> object:
        return object()

    def _dispatch(self, ctx: StepInput) -> str:
        # Test-change (task 609): dispatch brings the target forward itself
        # where the path needs it; emulate the pid path's bring-forward.
        if self.screen.front is self.max:
            ctx.bring_forward()
        front = self.screen.front
        self.clicks.append((ctx.pid, front.bundle if front else None))
        return "Path: pid (test)"

    def snapshot(self, app: str, pid: int) -> Snapshot:
        return Snapshot(app, pid, self.node, False)


def _click() -> Step:
    return Step(action="click", ref="a1")


def test_max_in_front_brings_the_target_forward_then_max_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _Desk(monkeypatch, tmp_path, True)
    prepared = desk.driver.prepare(desk.snapshot(_NOTES, 7), 42, _click(), lambda: True)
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
    prepared = desk.driver.prepare(desk.snapshot(_NOTES, 7), 42, _click(), lambda: True)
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
    prepared = desk.driver.prepare(desk.snapshot(_NOTES, 7), 42, _click(), lambda: True)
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
            desk.driver.prepare(desk.snapshot(_MAX, 5), 42, _click(), lambda: True)

    # Refused by pid too: a target under the front Max's pid that reports
    # another bundle id.
    desk.screen.front = desk.max
    desk.screen.running_apps = [FakeApp("test.disguised", 5)]
    with pytest.raises(DesktopError, match="cannot control itself"):
        desk.driver.prepare(desk.snapshot("test.disguised", 5), 42, _click(), lambda: True)
    assert desk.clicks == []
    assert desk.notes.activated == 0
