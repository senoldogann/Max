"""Task 610: native events stay ref-bound, even when a target changes mid-gesture."""

from unittest.mock import Mock, sentinel

import pytest

from maxd.desktop.control_steps import choose_context
from maxd.desktop.pointer_gestures import drag, hover, pointer_press, set_value
from maxd.desktop.service import DesktopError
from maxd.desktop.stop_tap import MAX_INPUT_TAG
from maxd.desktop.view import AxNode, Frame


def _events() -> Mock:
    events = Mock()
    events.kCGMouseButtonLeft = 0
    events.kCGMouseButtonRight = 1
    events.kCGEventLeftMouseDown = 1
    events.kCGEventLeftMouseUp = 2
    events.kCGEventLeftMouseDragged = 6
    events.kCGEventRightMouseDown = 3
    events.kCGEventRightMouseUp = 4
    events.kCGEventMouseMoved = 5
    events.kCGMouseEventClickState = 1

    def create(
        _source: object, kind: int, point: tuple[float, float], button: int
    ) -> tuple[int, tuple[float, float], int]:
        return kind, point, button

    events.CGEventCreateMouseEvent.side_effect = create
    return events


def _ax() -> Mock:
    ax = Mock()
    ax.AXUIElementSetMessagingTimeout.return_value = 0

    def find(_system: object, x: float, _y: float, _out: object) -> tuple[int, object]:
        return 0, sentinel.source if x < 20 else sentinel.destination

    ax.AXUIElementCopyElementAtPosition.side_effect = find
    return ax


def _source() -> tuple[object, AxNode]:
    return sentinel.source, AxNode("AXButton", 1, frame=Frame(0, 0, 10, 10))


def _destination() -> tuple[object, AxNode]:
    return sentinel.destination, AxNode("AXButton", 2, frame=Frame(20, 0, 10, 10))


def test_double_click_sets_each_click_count_and_uses_the_same_pid() -> None:
    events = _events()
    pointer_press(_ax(), events, 42, _source, double=True, flags=1 << 17)
    assert [call.args[0] for call in events.CGEventPostToPid.call_args_list] == [42] * 4
    assert [call.args[1][0] for call in events.CGEventPostToPid.call_args_list] == [1, 2, 1, 2]
    assert [call.args[-1] for call in events.CGEventSetIntegerValueField.call_args_list] == [
        MAX_INPUT_TAG,
        1,
        MAX_INPUT_TAG,
        1,
        MAX_INPUT_TAG,
        2,
        MAX_INPUT_TAG,
        2,
    ]
    assert [call.args[-1] for call in events.CGEventSetFlags.call_args_list] == [1 << 17] * 4


def test_right_click_and_hover_do_not_infer_a_coordinate() -> None:
    events = _events()
    pointer_press(_ax(), events, 42, _source, right=True)
    hover(_ax(), events, 42, _source)
    assert [call.args[1][0] for call in events.CGEventPostToPid.call_args_list] == [3, 4, 5]
    assert all(call.args[1][1] == (5, 5) for call in events.CGEventPostToPid.call_args_list)


def test_drag_revalidates_both_endpoints_and_drops_on_only_the_bound_target() -> None:
    events = _events()
    drag(_ax(), events, 42, _source, _destination)
    assert [call.args[1] for call in events.CGEventPostToPid.call_args_list] == [
        (1, (5, 5), 0),
        (6, (25, 5), 0),
        (2, (25, 5), 0),
    ]


def test_cancelled_drag_releases_at_its_origin_instead_of_dropping() -> None:
    events = _events()
    runs = 0

    def destination() -> tuple[object, AxNode]:
        nonlocal runs
        runs += 1
        if runs > 1:
            raise DesktopError("stopped")
        return _destination()

    with pytest.raises(DesktopError, match="stopped"):
        drag(_ax(), events, 42, _source, destination)
    assert [call.args[1] for call in events.CGEventPostToPid.call_args_list] == [
        (1, (5, 5), 0),
        (2, (5, 5), 0),
    ]


@pytest.mark.parametrize("scenario", ["unique", "duplicate", "late_duplicate"])
def test_context_choice_requires_a_new_menu_on_the_approved_ref(scenario: str) -> None:
    ax = _ax()
    opened = False
    reads = 0

    def open_menu() -> None:
        nonlocal opened
        opened = True

    def children(element: object, *_args: object) -> tuple[int, list[object]]:
        nonlocal reads
        if element is sentinel.source:
            return 0, [sentinel.menu] if opened else []
        if element is sentinel.menu:
            reads += 1
            ambiguous = scenario == "duplicate" or (scenario == "late_duplicate" and reads > 1)
            return 0, [sentinel.first, sentinel.second] if ambiguous else [sentinel.first]
        return 0, []

    def attribute(element: object, name: str, _arg: object) -> tuple[int, object]:
        if name == "AXRole":
            return 0, "AXMenu" if element is sentinel.menu else "AXMenuItem"
        return 0, "Open" if name == "AXTitle" else True

    ax.AXUIElementCopyAttributeValue.side_effect = attribute
    ax.AXUIElementCopyAttributeValues.side_effect = children
    ax.AXUIElementPerformAction.return_value = 0
    if scenario != "unique":
        with pytest.raises(DesktopError, match=r"unique|changed"):
            choose_context(ax, _source, open_menu, "Open")
        ax.AXUIElementPerformAction.assert_not_called()
    else:
        choose_context(ax, _source, open_menu, "Open")
        ax.AXUIElementPerformAction.assert_called_once_with(sentinel.first, "AXPress")


def test_set_value_rechecks_the_exact_value_in_the_focused_field() -> None:
    ax = _ax()
    ax.AXUIElementCopyAttributeValue.side_effect = [(0, sentinel.source), (0, "old")]
    ax.AXUIElementSetAttributeValue.return_value = 0

    def field() -> tuple[object, AxNode]:
        return sentinel.source, AxNode("AXTextField", 1)

    with pytest.raises(DesktopError, match="exact"):
        set_value(ax, sentinel.root, field, "new")
    ax.AXUIElementSetAttributeValue.assert_called_once_with(sentinel.source, "AXValue", "new")
