"""A CLI retry whose text differs from what already went out: a new turn, never a splice.

A new message that follows no tool call is normally the CLI retrying after a break, and
it repeats the text already streamed, so only the part past the shared prefix goes out.
When the retried message says something else instead, the two wordings must not be stitched
together at their common prefix into one garbled reply.
"""

import json
from collections.abc import Mapping, Sequence

from maxd.providers.base import Done, ProviderEvent, TextDelta, ToolCall, Usage
from maxd.providers.claude_cli.parse import ReplyStream


def _line(payload: Mapping[str, object]) -> str:
    return json.dumps(payload) + "\n"


def _message_start(message_id: str) -> str:
    return _line(
        {
            "type": "stream_event",
            "event": {"type": "message_start", "message": {"id": message_id}},
        }
    )


def _delta(text: str) -> str:
    return _line(
        {
            "type": "stream_event",
            "event": {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": text},
            },
            "parent_tool_use_id": None,
        }
    )


def _assistant_text(text: str) -> str:
    return _line({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})


def _tool_use(call_id: str, name: str) -> str:
    return _line(
        {
            "type": "assistant",
            "message": {"content": [{"type": "tool_use", "id": call_id, "name": name}]},
        }
    )


def _result(text: str) -> str:
    return _line(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": text,
            "usage": {"input_tokens": 2, "output_tokens": 3},
        }
    )


def _reply_text(events: Sequence[ProviderEvent]) -> str:
    return "".join(event.text for event in events if isinstance(event, TextDelta))


def test_a_repeating_retry_stays_one_turn() -> None:
    """The common case: the CLI repeats the whole answer. It is one reply, not two."""
    stream = ReplyStream()
    events: list[ProviderEvent] = []
    for message_id in ("retry-1", "retry-2"):
        events += stream.parse(_message_start(message_id))
        events += stream.parse(_delta("The weekly notes "))
        events += stream.parse(_delta("are ready."))
    events += stream.parse(_assistant_text("The weekly notes are ready."))
    events += stream.parse(_result("The weekly notes are ready."))
    assert _reply_text(events) == "The weekly notes are ready."
    assert not any(event.starts_turn for event in events if isinstance(event, TextDelta))
    assert events[-2:] == [Usage(input_tokens=2, output_tokens=3), Done()]


def test_a_retry_that_diverges_at_the_first_character_starts_a_new_turn() -> None:
    stream = ReplyStream()
    assert stream.parse(_message_start("retry-1")) == []
    assert stream.parse(_delta("Hello wor")) == [TextDelta("Hello wor")]
    assert stream.parse(_message_start("retry-2")) == []
    [first] = stream.parse(_delta("Welcome"))
    assert first == TextDelta("\n\nWelcome", starts_turn=True)
    assert stream.parse(_delta(" back.")) == [TextDelta(" back.")]


def test_a_retry_that_diverges_after_a_shared_prefix_starts_a_new_turn() -> None:
    """The retry shares "Hello " but says something else: a new turn, never
    "Hello wori there"."""
    stream = ReplyStream()
    assert stream.parse(_message_start("retry-1")) == []
    events: list[ProviderEvent] = stream.parse(_delta("Hello wor"))
    assert stream.parse(_message_start("retry-2")) == []
    [first] = stream.parse(_delta("Hello there"))
    assert first == TextDelta("\n\nHello there", starts_turn=True)
    events += [first]
    events += stream.parse(_delta(", answer."))
    assert _reply_text(events) == "Hello wor\n\nHello there, answer."


def test_a_retry_shorter_than_what_went_out_adds_nothing() -> None:
    stream = ReplyStream()
    assert stream.parse(_message_start("retry-1")) == []
    assert stream.parse(_delta("The weekly notes are ready.")) == [
        TextDelta("The weekly notes are ready.")
    ]
    assert stream.parse(_message_start("retry-2")) == []
    assert stream.parse(_delta("The weekly notes")) == []
    assert stream.parse(_delta(" are")) == []
    assert stream.parse(_delta(" ready.")) == []


def test_a_final_answer_shorter_than_the_retried_partial_starts_a_new_turn() -> None:
    """Found by dot's audit of main d7a237a5 (task 783): a retried partial "Count: 120"
    then a completed "Count: 12" left 120 as the answer."""
    stream = ReplyStream()
    events: list[ProviderEvent] = stream.parse(_message_start("retry-1"))
    events += stream.parse(_delta("Count: 120"))
    events += stream.parse(_message_start("retry-2"))
    events += stream.parse(_delta("Count: 12"))
    events += stream.parse(_assistant_text("Count: 12"))
    assert events == [TextDelta("Count: 120")]
    assert stream.parse(_result("Count: 12")) == [
        TextDelta("\n\nCount: 12", starts_turn=True),
        Usage(input_tokens=2, output_tokens=3),
        Done(),
    ]


def test_a_final_answer_trimming_only_trailing_whitespace_adds_nothing() -> None:
    stream = ReplyStream()
    assert stream.parse(_message_start("m1")) == []
    assert stream.parse(_delta("Count: 12\n\n")) == [TextDelta("Count: 12\n\n")]
    assert stream.parse(_result("Count: 12")) == [Usage(input_tokens=2, output_tokens=3), Done()]


def test_a_shorter_final_answer_never_takes_the_partials_leading_whitespace() -> None:
    """Found by the independent review of #864 (task 783): a partial streamed after a
    turn break kept its leading blank line, and the final answer inherited it."""
    stream = ReplyStream()
    stream.parse(_message_start("retry-1"))
    stream.parse(_delta("\n\nCount: 120"))
    assert stream.parse(_result("Count: 12")) == [
        TextDelta("\n\nCount: 12", starts_turn=True),
        Usage(input_tokens=2, output_tokens=3),
        Done(),
    ]


def test_a_blank_final_answer_adds_nothing() -> None:
    """Found by the independent review of #864 (task 783): a blank result matched every
    partial as its prefix and started an empty turn."""
    stream = ReplyStream()
    stream.parse(_message_start("m1"))
    stream.parse(_delta("  Count: 120"))
    assert stream.parse(_result("   ")) == [Usage(input_tokens=2, output_tokens=3), Done()]


def test_a_final_answer_differing_only_in_trailing_whitespace_adds_nothing() -> None:
    """Found by the independent review of #864 (task 783): an equal body with other
    trailing whitespace was planned as a departure and repeated the answer."""
    stream = ReplyStream()
    stream.parse(_message_start("m1"))
    stream.parse(_delta("Count: 12\n"))
    assert stream.parse(_result("Count: 12 ")) == [Usage(input_tokens=2, output_tokens=3), Done()]


def test_a_diverging_assistant_line_starts_a_new_turn_with_its_whole_text() -> None:
    stream = ReplyStream()
    assert stream.parse(_message_start("message-1")) == []
    assert stream.parse(_delta("Hello wor")) == [TextDelta("Hello wor")]
    assert stream.parse(_message_start("message-2")) == []
    assert stream.parse(_assistant_text("Hello there, answer.")) == [
        TextDelta("\n\nHello there, answer.", starts_turn=True)
    ]


def test_a_diverging_result_line_starts_a_new_turn_with_its_whole_text() -> None:
    stream = ReplyStream()
    assert stream.parse(_message_start("message-1")) == []
    assert stream.parse(_delta("Hello wor")) == [TextDelta("Hello wor")]
    assert stream.parse(_message_start("message-2")) == []
    assert stream.parse(_result("Hello there, answer.")) == [
        TextDelta("\n\nHello there, answer.", starts_turn=True),
        Usage(input_tokens=2, output_tokens=3),
        Done(),
    ]


def test_a_diverging_turn_after_a_tool_call_never_repeats_the_previous_turn() -> None:
    """Some streams carry no message starts; the tool call is then the boundary, and the
    later turn is a turn of its own even when it shares a prefix with the previous one."""
    stream = ReplyStream()
    assert stream.parse(_delta("Done.")) == [TextDelta("Done.")]
    assert stream.parse(_tool_use("tool-1", "mcp__max__example")) == [ToolCall("tool-1", "example")]
    assert stream.parse(_delta("Done. Next")) == [TextDelta("\n\nDone. Next", starts_turn=True)]

    diverging = ReplyStream()
    assert diverging.parse(_delta("The weekly notes are ready.")) == [
        TextDelta("The weekly notes are ready.")
    ]
    assert diverging.parse(_tool_use("tool-1", "mcp__max__example")) == [
        ToolCall("tool-1", "example")
    ]
    assert diverging.parse(_delta("Different.")) == [TextDelta("\n\nDifferent.", starts_turn=True)]


def _block_delta(index: int, text: str) -> str:
    return _line(
        {
            "type": "stream_event",
            "event": {
                "type": "content_block_delta",
                "index": index,
                "delta": {"type": "text_delta", "text": text},
            },
            "parent_tool_use_id": None,
        }
    )


def _assistant_blocks(message_id: str, blocks: Sequence[Mapping[str, object]]) -> str:
    return _line({"type": "assistant", "message": {"id": message_id, "content": list(blocks)}})


def _text_block(text: str) -> Mapping[str, object]:
    return {"type": "text", "text": text}


def test_a_message_with_two_text_blocks_is_one_answer_not_a_retry() -> None:
    """The deltas of both blocks join into one text; so do the blocks, one line or one per block."""
    one_line = [_assistant_blocks("m1", [_text_block("A. "), _text_block("B.")])]
    per_block = [
        _assistant_blocks("m1", [_text_block("A. ")]),
        _assistant_blocks("m1", [_text_block("B.")]),
    ]
    for assistant_lines in (one_line, per_block):
        stream = ReplyStream()
        events: list[ProviderEvent] = stream.parse(_message_start("m1"))
        events += stream.parse(_block_delta(0, "A. "))
        events += stream.parse(_block_delta(1, "B."))
        for assistant_line in assistant_lines:
            events += stream.parse(assistant_line)
        events += stream.parse(_result("A. B."))
        assert _reply_text(events) == "A. B."
        assert not any(event.starts_turn for event in events if isinstance(event, TextDelta))


def test_text_tool_call_text_on_one_line_marks_only_the_later_text() -> None:
    """No message starts: the tool call inside the line is the boundary, and the turn break
    belongs to the text after it, never to the reply's first text."""
    stream = ReplyStream()
    line = _assistant_blocks(
        "m1",
        [
            _text_block("Look."),
            {"type": "tool_use", "id": "tool-1", "name": "mcp__max__example"},
            _text_block("Done."),
        ],
    )
    assert stream.parse(line) == [
        TextDelta("Look."),
        ToolCall("tool-1", "example"),
        TextDelta("\n\nDone.", starts_turn=True),
    ]
    assert stream.parse(_result("Done.")) == [Usage(input_tokens=2, output_tokens=3), Done()]


def test_a_result_differing_only_in_leading_whitespace_adds_nothing() -> None:
    stream = ReplyStream()
    assert stream.parse(_message_start("m1")) == []
    assert stream.parse(_delta("\n\nHello")) == [TextDelta("\n\nHello")]
    assert stream.parse(_result("Hello")) == [Usage(input_tokens=2, output_tokens=3), Done()]

    extending = ReplyStream()
    assert extending.parse(_message_start("m1")) == []
    assert extending.parse(_delta("\n\nHel")) == [TextDelta("\n\nHel")]
    assert extending.parse(_result("Hello")) == [
        TextDelta("lo"),
        Usage(input_tokens=2, output_tokens=3),
        Done(),
    ]
