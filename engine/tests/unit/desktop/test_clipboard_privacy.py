"""Task 610: raw clipboard results never enter later-turn tool digests."""

from maxd.api.run_stream import ToolLedger, keep_event
from maxd.providers.base import ToolCall, ToolResult


def test_clipboard_write_keeps_identity_without_text() -> None:
    call = ToolCall("write-id", "desktop_clipboard_write", '{"text":"private fixture"}')
    assert keep_event(call) == ToolCall("write-id", "desktop_clipboard_write")


def test_clipboard_read_result_is_not_retained() -> None:
    ledger = ToolLedger(keep=True)
    ledger.note_call(ToolCall("read-id", "desktop_clipboard_read"))
    ledger.note_result(ToolResult("read-id", "private fixture", False))
    assert not ledger.uses
    assert "read-id" not in ledger.calls


def test_a_fenced_result_without_its_call_is_not_retained() -> None:
    ledger = ToolLedger(keep=True)
    ledger.note_result(ToolResult("unmatched", '<clipboard nonce="test">\nprivate fixture', False))
    ledger.note_result(ToolResult("ordinary", "ordinary result", False))
    assert [use.result for use in ledger.uses] == ["ordinary result"]
