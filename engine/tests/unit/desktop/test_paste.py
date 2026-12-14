"""Task 610: paste works only through selected text on the focused Mac field."""

from unittest.mock import Mock, sentinel

import pytest

from maxd.desktop.input import Step
from maxd.desktop.native_input import keyboard
from maxd.desktop.service import DesktopError
from maxd.desktop.view import AxNode


@pytest.mark.parametrize("text", ["hello", "one\ntwo"])
@pytest.mark.parametrize("status", [0, -25205, -25208, -25204])
def test_paste_never_sends_keystrokes(text: str, status: int) -> None:
    step = Step(action="paste", ref="a1", text=text)
    ax = Mock()
    events = Mock()
    ax.AXUIElementCopyAttributeValue.return_value = (0, sentinel.field)
    ax.AXUIElementSetAttributeValue.return_value = status
    args = (ax, events, 42, sentinel.root, sentinel.field, AxNode("AXTextArea", 1), step)
    if status:
        with pytest.raises(DesktopError, match="paste"):
            keyboard(*args)
    else:
        keyboard(*args)
    ax.AXUIElementSetAttributeValue.assert_called_once_with(sentinel.field, "AXSelectedText", text)
    assert not events.mock_calls


@pytest.mark.parametrize(("focus", "role"), [(False, "AXTextArea"), (True, "AXSecureTextField")])
def test_paste_does_not_touch_the_wrong_field(focus: bool, role: str) -> None:
    ax = Mock()
    ax.AXUIElementCopyAttributeValue.return_value = (0, sentinel.field if focus else sentinel.other)
    events = Mock()
    with pytest.raises(DesktopError, match="focus"):
        keyboard(
            ax,
            events,
            42,
            sentinel.root,
            sentinel.field,
            AxNode(role, 1),
            Step(action="paste", ref="a1", text="fixture"),
        )
    ax.AXUIElementSetAttributeValue.assert_not_called()
    assert not events.mock_calls
