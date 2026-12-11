"""Unit tests: only a focus step activates, and the owner gets focus back (task 138)."""

from maxd.desktop.focus import plan_focus, restore_needed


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
