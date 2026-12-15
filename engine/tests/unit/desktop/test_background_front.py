"""Unit tests: system-wide key focus and control window frame (task 609)."""

from test_background_harness import AXStub

from maxd.desktop.front import control_window_frame, same_frame, system_focus


def test_system_focus_reads_focused_app_pid_and_element() -> None:
    """Review finding 3: panels take key focus without moving the
    layer-0 front pid, so focus is read system-wide."""
    element = object()
    ax = AXStub(element)
    assert system_focus(ax) == (7, element)
    ax.focused_app_pid = 999
    ax.focused_element = object()
    pid, focused = system_focus(ax)
    assert pid == 999 and focused is ax.focused_element


def test_control_window_frame_reads_the_ax_window() -> None:
    """Review finding 7: the control's own window, not the app's first."""
    ax = AXStub(object())
    assert control_window_frame(ax, ax.element) == (0.0, 0.0, 800.0, 600.0)
    ax.window_frame = (10.0, 20.0, 300.0, 200.0)
    assert control_window_frame(ax, ax.element) == (10.0, 20.0, 300.0, 200.0)
    ax.window_frame = None
    assert control_window_frame(ax, ax.element) is None


def test_same_frame_tolerates_a_point_but_not_another_window() -> None:
    assert same_frame((0.0, 0.0, 800.0, 600.0), (0.5, 0.0, 800.0, 600.0))
    assert not same_frame((0.0, 0.0, 800.0, 600.0), (500.0, 0.0, 800.0, 600.0))
    assert not same_frame((0.0, 0.0, 800.0, 600.0), (0.0, 0.0, 400.0, 600.0))
