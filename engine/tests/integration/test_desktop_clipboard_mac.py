"""Task 610: native pasteboard round-trip on a per-test, non-general board."""

import sys
from importlib import import_module

import pytest

from maxd.desktop.clipboard import MacClipboard

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires AppKit"),
]


def test_native_clipboard_adapter_uses_only_the_injected_unique_board() -> None:
    kit = import_module("AppKit")
    board = kit.NSPasteboard.pasteboardWithUniqueName()
    kind = kit.NSPasteboardTypeString
    adapter = MacClipboard(lambda: (board, kind))
    text = "Local fixture çö\nsecond line"
    try:
        adapter.write_text(text, adapter.generation(), lambda: True)
        assert adapter.read_text(lambda: True) == text
    finally:
        board.releaseGlobally()
