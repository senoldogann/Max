"""Task 610: clipboard approval and native boundaries stay separate from paste."""

from unittest.mock import Mock

import pytest

from maxd.agent.taint import asks_when_tainted, taints_conversation
from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.presentation import approval_presentation
from maxd.desktop.clipboard import MacClipboard
from maxd.desktop.service import DesktopError


def test_read_taints_but_a_write_result_carries_no_outside_data() -> None:
    assert taints_conversation("desktop_clipboard_read")
    assert not taints_conversation("desktop_clipboard_write")


def test_tainted_write_card_shows_exact_text() -> None:
    text = "Turkish ç ı Finnish ö ä"
    tool = "desktop_clipboard_write"
    target = ToolTarget("", "replace clipboard", name="Mac clipboard", stored=(("Text", text),))
    assert asks_when_tainted(tool, True) and not asks_when_tainted(tool, False)
    card = approval_presentation(tool, "send", target)
    assert [row.value for row in card.details if row.label == "Text"] == [text]


def test_native_adapter_will_not_overwrite_after_an_observed_new_copy() -> None:
    board = Mock()
    board.changeCount.return_value = 10
    clipboard = MacClipboard(lambda: (board, "public.utf8-plain-text"))
    before = clipboard.generation()
    board.changeCount.return_value = 11
    with pytest.raises(DesktopError, match="changed"):
        clipboard.write_text("fixture", before, lambda: True)
    board.clearContents.assert_not_called()
    board.setString_forType_.assert_not_called()


def test_native_adapter_rechecks_permission_before_touching_contents() -> None:
    board = Mock()
    clipboard = MacClipboard(lambda: (board, "public.utf8-plain-text"))
    with pytest.raises(DesktopError, match="no longer approved"):
        clipboard.read_text(lambda: False)
    with pytest.raises(DesktopError, match="no longer approved"):
        clipboard.write_text("fixture", 0, lambda: False)
    assert not board.mock_calls


def test_write_liveness_refuses_a_taint_change_while_the_card_waits() -> None:
    """Found when #764 split the clipboard liveness out of approval_gate.py (task 631)."""
    from maxd.agent.tools.gate_clipboard import clipboard_write_live

    taint = [True]
    check = clipboard_write_live(lambda: True, lambda: taint[0], True)
    assert check()
    taint[0] = False
    assert not check()
    assert not clipboard_write_live(lambda: False, lambda: False, False)()
