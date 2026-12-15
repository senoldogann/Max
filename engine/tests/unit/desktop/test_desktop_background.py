"""Unit tests: desktop control without taking the owner's focus (task 138).

Clicks and keys are posted to the target pid, so the app may sit behind the
owner's front app. Only a focus step activates, and the owner's app comes
back when that step's batch ends. Activation goes through AX, then Launch
Services, never activateWithOptions_ (task 323).
"""

from pathlib import Path

import pytest

from maxd.desktop.background import StepInput
from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, Snapshot
from maxd.desktop.view import AxNode
from support.fake_mac import FakeApp, FakeMac, NoWindowAX


def _driver(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mac: FakeMac) -> MacDriver:
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(driver, "_interfaces", lambda: (NoWindowAX(), None, None, mac, mac))
    return driver


def _quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("maxd.desktop.mac.FOCUS_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr("maxd.desktop.launch.FOCUS_POLL_SECONDS", 0.005)


def test_a_click_reaches_a_background_app_without_activating_anything(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor, other = FakeApp("test.editor", 7), FakeApp("test.other", 9)
    driver = _driver(monkeypatch, tmp_path, FakeMac([editor, other], other))
    node = AxNode("AXButton", 42, title="Send")
    monkeypatch.setattr(driver, "_pid", 7)
    monkeypatch.setattr(driver, "_elements", {42: (object(), node)})

    def guard(*_args: object, tainted: bool = False) -> AxNode:
        assert not tainted
        return node

    def app_element(*_args: object) -> object:
        return object()

    def no_settle(*_args: object) -> None:
        return None

    clicks: list[int] = []

    def dispatch(ctx: StepInput) -> str:
        # Test-change (task 609): the seam moved from mac.click to dispatch.
        clicks.append(ctx.pid)
        return "Path: pid (test)"

    monkeypatch.setattr("maxd.desktop.mac.guard_control", guard)
    monkeypatch.setattr("maxd.desktop.mac.settle", no_settle)
    monkeypatch.setattr("maxd.desktop.mac.app_element", app_element)
    monkeypatch.setattr(driver.paths, "dispatch", dispatch)

    prepared = driver.prepare(
        Snapshot("test.editor", 7, node, False), 42, Step(action="click", ref="a1"), lambda: True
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
    other = FakeApp("test.other", 9)
    driver = _driver(monkeypatch, tmp_path, FakeMac([other], other))
    monkeypatch.setattr(driver, "_pid", 7)
    with pytest.raises(DesktopError, match="changed while waiting"):
        driver.prepare(
            Snapshot("test.editor", 7, AxNode("AXButton", 42, title="Send"), False),
            42,
            Step(action="click", ref="a1"),
            lambda: True,
        )


def test_a_focus_step_puts_the_owners_app_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor, other = FakeApp("test.editor", 7), FakeApp("test.other", 9)
    # macOS shows the activation a few reads later, not at once.
    mac = FakeMac([editor, other], editor, lag=3)
    driver = _driver(monkeypatch, tmp_path, mac)

    assert driver.focus("test.other") == "test.other"
    # The AX raise was enough: Launch Services was not asked.
    assert other.activated == 1
    assert mac.launches == []
    assert mac.front is other
    assert driver.restore_focus() == "test.editor"
    assert mac.front is editor
    assert editor.activated == 1
    # A restored focus is remembered once, not on every later batch.
    assert driver.restore_focus() is None


def test_a_focus_the_ax_raise_cannot_make_goes_through_launch_services(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 314: from MaxAgent, macOS refuses most activations; Launch Services still works."""
    editor, other = FakeApp("test.editor", 7), FakeApp("test.other", 9, raises=False)
    mac = FakeMac([editor, other], editor)
    driver = _driver(monkeypatch, tmp_path, mac)
    _quick(monkeypatch)

    driver.focus("test.other")
    assert mac.front is other
    assert mac.launches == [(False, "/Applications/test.other.app")]
    assert other.activated == 2


def test_a_restore_that_cannot_activate_is_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor = FakeApp("test.editor", 7, raises=False, reopens=False)
    other = FakeApp("test.other", 9)
    driver = _driver(monkeypatch, tmp_path, FakeMac([editor, other], editor))
    _quick(monkeypatch)

    driver.focus("test.other")
    with pytest.raises(DesktopError, match="could not be brought back"):
        driver.restore_focus()
    assert editor.activated == 2


def test_focus_stays_where_the_owner_put_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor, other, third = (
        FakeApp("test.editor", 7),
        FakeApp("test.other", 9),
        FakeApp("test.third", 11),
    )
    mac = FakeMac([editor, other, third], editor)
    driver = _driver(monkeypatch, tmp_path, mac)

    driver.focus("test.other")
    # The owner switched to another app before the batch ended.
    mac.front = third
    assert driver.restore_focus() is None
    assert editor.activated == 0


def test_a_focus_macos_never_shows_fails_and_restores_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor = FakeApp("test.editor", 7)
    # Both ways are asked, but the owner's app stays in front.
    other = FakeApp("test.other", 9, raises=False, reopens=False)
    mac = FakeMac([editor, other], editor)
    driver = _driver(monkeypatch, tmp_path, mac)
    _quick(monkeypatch)

    with pytest.raises(DesktopError, match=r"test\.other could not be brought forward"):
        driver.focus("test.other")
    assert other.activated == 2
    # Nothing moved, so nothing is put back and no focus is claimed.
    assert driver.restore_focus() is None
    assert editor.activated == 0


def test_a_focus_that_lands_after_the_wait_still_gives_focus_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A focus step's activation can land only after the step stopped waiting
    (M44): the owner's app is still put back when the batch ends."""
    editor, other = FakeApp("test.editor", 7), FakeApp("test.other", 9)
    # The activation lands only after many reads, past any wait of the step.
    mac = FakeMac([editor, other], editor, lag=1000)
    driver = _driver(monkeypatch, tmp_path, mac)
    _quick(monkeypatch)

    with pytest.raises(DesktopError, match=r"test\.other could not be brought forward"):
        driver.focus("test.other")
    assert mac.front is editor, "the test needs the target to land late"
    for _ in range(1000):
        mac.front_pid()
    assert mac.front is other, "the target came forward only after the wait"
    mac.lag = 0

    assert driver.restore_focus() == "test.editor"
    assert mac.front is editor
    assert driver.restore_focus() is None


def test_a_restore_macos_never_shows_is_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The owner's app is asked both ways but never shows.
    editor = FakeApp("test.editor", 7, raises=False, reopens=False)
    other = FakeApp("test.other", 9)
    driver = _driver(monkeypatch, tmp_path, FakeMac([editor, other], editor))
    _quick(monkeypatch)

    driver.focus("test.other")
    with pytest.raises(DesktopError, match="could not be brought back"):
        driver.restore_focus()
    assert editor.activated == 2
