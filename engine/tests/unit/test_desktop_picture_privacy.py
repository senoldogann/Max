"""Task 606: captured text is transient, not copied into a later turn."""

from maxd.api.run_stream import ToolLedger, keep_event
from maxd.providers.base import ToolCall, ToolResult


def test_desktop_picture_metadata_never_replays_screen_content() -> None:
    raw = ToolCall("shot", "desktop_screenshot", '{"app":"Private Fixture"}')
    kept = keep_event(raw)
    assert kept == ToolCall("shot", "desktop_screenshot")
    assert isinstance(kept, ToolCall)
    ledger = ToolLedger(True)
    ledger.note_call(kept)
    ledger.note_result(ToolResult("shot", "Private Fixture line"))
    ledger.note_result(ToolResult("unknown", "Unmatched Fixture line"))
    assert ledger.digest() == "- desktop_screenshot -> private details not retained"
