"""Unit tests: only a focus step activates, and the owner gets focus back (task 138)."""

import pytest

from maxd.desktop.apps import wait_until
from maxd.desktop.focus import choose_input_path, plan_focus, restore_needed


def test_click_type_press_and_scroll_never_activate() -> None:
    for action in ("click", "type", "press", "scroll"):
        plan = plan_focus(action, "test.editor", "test.other")
        assert plan.activate is False
        assert plan.restore_to is None
        assert plan.note is None


def test_focus_step_remembers_the_owners_front_app() -> None:
    plan = plan_focus("focus", "test.editor", "test.other")
    assert plan.activate is True
    assert plan.restore_to == "test.other"
    assert "test.other" in (plan.note or "")


def test_focus_step_on_an_app_already_in_front_restores_nothing() -> None:
    plan = plan_focus("focus", "test.editor", "test.editor")
    assert plan.activate is True
    assert plan.restore_to is None


def test_focus_step_without_a_readable_front_app_restores_nothing() -> None:
    plan = plan_focus("focus", "test.editor", None)
    assert plan.activate is True
    assert plan.restore_to is None


def test_focus_goes_back_only_while_the_activated_app_is_still_front() -> None:
    assert restore_needed("test.other", "test.editor", "test.editor")
    # The owner moved on by hand: their choice stays.
    assert not restore_needed("test.other", "test.editor", "test.third")
    assert not restore_needed("test.other", "test.editor", None)
    assert not restore_needed(None, "test.editor", "test.editor")
    assert not restore_needed("test.editor", "test.editor", "test.editor")


class _Clock:
    """A fake clock that only moves when the poll sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _reads(*fronts: str | None) -> list[str | None]:
    return list(fronts)


def test_an_activation_not_yet_visible_is_waited_for() -> None:
    clock = _Clock()
    fronts = _reads("test.owner", "test.owner", "test.target")
    assert wait_until(lambda: fronts.pop(0) == "test.target", clock.time, clock.sleep, 1.0, 0.025)
    assert clock.sleeps == [0.025, 0.025]


def test_an_activation_that_never_shows_is_not_a_focus() -> None:
    clock = _Clock()
    reads: list[str | None] = []

    def owner_stays() -> str | None:
        reads.append("test.owner")
        return "test.owner"

    assert not wait_until(
        lambda: owner_stays() == "test.target", clock.time, clock.sleep, 0.1, 0.025
    )
    # Bounded: it gives up at the deadline instead of polling forever.
    assert clock.now == pytest.approx(0.1)
    assert len(reads) == 5


def test_an_unreadable_front_app_is_not_the_target() -> None:
    clock = _Clock()
    unreadable: str | None = None
    assert not wait_until(lambda: unreadable == "test.target", clock.time, clock.sleep, 0.05, 0.025)


def test_choose_input_path_prefers_cua_then_real_then_pid() -> None:
    assert choose_input_path(True, False)[0] == "cua"
    assert choose_input_path(True, True)[0] == "cua"
    path, reason = choose_input_path(False, True, "cua-driver is not installed")
    assert path == "real"
    assert "owner away" in reason and "not installed" in reason
    path, reason = choose_input_path(False, False, "background driver off")
    assert path == "pid"
    assert "owner present" in reason and "background driver off" in reason
