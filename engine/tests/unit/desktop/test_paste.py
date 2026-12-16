"""Task 631: paste works only through selected text on the focused Mac field."""

from unittest.mock import Mock, sentinel

import pytest

from maxd.desktop.native_input import attempt_ax_type, require_focused, require_text_field
from maxd.desktop.service import DesktopError
from maxd.desktop.view import AxNode


@pytest.mark.parametrize("text", ["hello", "one\ntwo"])
@pytest.mark.parametrize("status", [0, -25205, -25208, -25204])
def test_paste_never_sends_keystrokes(text: str, status: int) -> None:
    ax = Mock()
    ax.AXUIElementSetAttributeValue.return_value = status
    if status:
        with pytest.raises(DesktopError, match="paste"):
            attempt_ax_type(ax, sentinel.field, text, direct=True)
    else:
        assert attempt_ax_type(ax, sentinel.field, text, direct=True)
    ax.AXUIElementSetAttributeValue.assert_called_once_with(sentinel.field, "AXSelectedText", text)


@pytest.mark.parametrize(("focus", "role"), [(False, "AXTextArea"), (True, "AXSecureTextField")])
def test_paste_does_not_touch_the_wrong_field(focus: bool, role: str) -> None:
    ax = Mock()
    ax.AXUIElementCopyAttributeValue.return_value = (
        0,
        sentinel.field if focus else sentinel.other,
    )
    with pytest.raises(DesktopError, match="focus"):
        require_focused(ax, sentinel.root, sentinel.field)
        require_text_field(AxNode(role, 1))
    ax.AXUIElementSetAttributeValue.assert_not_called()
