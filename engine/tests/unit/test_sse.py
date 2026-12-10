"""SSE frames carry the event id, type and JSON payload."""

from maxd.api.sse import format_sse_event


def test_format_sse_event() -> None:
    frame = format_sse_event(7, {"type": "text_delta", "text": "Hi"})
    assert frame == 'id: 7\nevent: text_delta\ndata: {"type":"text_delta","text":"Hi"}\n\n'


def test_format_sse_event_escapes_newlines_in_data() -> None:
    frame = format_sse_event(1, {"type": "text_delta", "text": "a\nb"})
    assert frame.count("\n") == 4
    assert "\\n" in frame
