"""Unit tests for the tool digest and the history budget (task 338).

Max rebuilds history from message text only, so a fact a tool found in an
earlier turn was lost and a long chat grew without a cap. These tests pin
the two pure functions that fix that: ``digest_tool_uses`` keeps a short
record of a run's tool calls with the assistant message, and
``build_history`` folds older turns into a stored summary once the history
passes its budget, keeping the newest turns verbatim.
"""

from maxd.agent.history import (
    HISTORY_BUDGET_CHARS,
    HistoryTurn,
    ToolUse,
    build_history,
    digest_tool_uses,
)
from maxd.attachments.records import PromptAttachment


def _turns(count: int, size: int = 100) -> list[HistoryTurn]:
    return [
        HistoryTurn(
            id=f"m{index}",
            role="user" if index % 2 == 0 else "assistant",
            text=f"turn {index} " + "x" * size,
        )
        for index in range(count)
    ]


def test_digest_records_call_arguments_and_short_result() -> None:
    digest = digest_tool_uses(
        [ToolUse("web_fetch", '{"url": "https://example.test/"}', "The gate code is 4815.")]
    )
    assert digest is not None
    assert "web_fetch" in digest
    assert "example.test" in digest
    assert "4815" in digest


def test_digest_is_none_without_tool_calls() -> None:
    assert digest_tool_uses([]) is None


def test_digest_caps_long_results_and_marks_errors() -> None:
    digest = digest_tool_uses(
        [
            ToolUse("browser_look", None, "y" * 5000),
            ToolUse("web_fetch", None, "connection refused", is_error=True),
        ]
    )
    assert digest is not None
    assert len(digest) < 1200
    assert "error" in digest
    assert "connection refused" in digest


def test_digest_collapses_whitespace() -> None:
    digest = digest_tool_uses([ToolUse("calendar_events", None, "line one\n\n  line two")])
    assert digest is not None
    assert "line one line two" in digest
    assert "\n\n" not in digest


def test_short_history_stays_verbatim_with_its_digest() -> None:
    turns = [
        HistoryTurn("m1", "user", "What is the gate code?"),
        HistoryTurn("m2", "assistant", "It is 4815.", digest="- web_fetch -> gate code 4815"),
        HistoryTurn("m3", "user", "Thanks"),
    ]
    window = build_history(turns, summary=None, summary_through=None)
    assert not window.folded
    assert [message.role for message in window.messages] == ["user", "assistant", "user"]
    assert "gate code 4815" in window.messages[1].text
    assert "It is 4815." in window.messages[1].text


def test_long_history_folds_older_turns_and_stays_under_budget() -> None:
    turns = _turns(200, size=400)
    window = build_history(turns, summary=None, summary_through=None)
    assert window.folded
    total = sum(len(message.text) for message in window.messages)
    assert total <= HISTORY_BUDGET_CHARS
    # The newest turns stay verbatim, including the latest one.
    assert window.messages[-1].text == turns[-1].text
    assert window.messages[-12].text == turns[-12].text
    # The summary leads and names what it folded.
    assert "Summary of earlier turns" in window.messages[0].text
    assert window.summary is not None
    assert window.summary_through is not None


def test_folded_summary_carries_tool_digests() -> None:
    turns = _turns(80, size=400)
    turns[1] = HistoryTurn("m1", "assistant", "Found it.", digest="- web_fetch -> gate code 4815")
    window = build_history(turns, summary=None, summary_through=None)
    assert window.summary is not None
    assert "4815" in window.summary


def test_stored_summary_is_reused_and_extended_not_rebuilt() -> None:
    turns = _turns(200, size=400)
    first = build_history(turns, summary=None, summary_through=None)
    assert first.summary is not None and first.summary_through is not None
    # The same history again: nothing new folds, the summary stands.
    again = build_history(turns, summary=first.summary, summary_through=first.summary_through)
    assert not again.folded
    assert again.summary == first.summary
    assert again.messages[0].text == first.messages[0].text
    # More turns arrive: the summary extends past the old watermark.
    longer = [*turns, *_turns(40, size=400)]
    longer = [HistoryTurn(f"m{index}", turn.role, turn.text) for index, turn in enumerate(longer)]
    extended = build_history(longer, summary=first.summary, summary_through=first.summary_through)
    assert extended.folded
    assert extended.summary_through != first.summary_through
    total = sum(len(message.text) for message in extended.messages)
    assert total <= HISTORY_BUDGET_CHARS


def test_unknown_watermark_refolds_from_scratch() -> None:
    turns = _turns(200, size=400)
    window = build_history(turns, summary="stale summary", summary_through="gone")
    assert window.folded
    assert window.summary is not None
    assert "stale summary" not in window.summary


def test_one_huge_latest_turn_is_never_folded() -> None:
    turns = [*_turns(50, size=400), HistoryTurn("last", "user", "z" * (HISTORY_BUDGET_CHARS + 1))]
    window = build_history(turns, summary=None, summary_through=None)
    assert window.messages[-1].text.startswith("z")
    assert len(window.messages[-1].text) == HISTORY_BUDGET_CHARS + 1


def test_folded_summary_carries_attachment_stubs() -> None:
    """Task 574 review: folding dropped the video stub with its turn.

    While the turn travelled verbatim the stub named the video and said
    Max cannot watch it; the folded summary must keep saying so, as it
    keeps an earlier file's stub.
    """
    turns = _turns(80, size=400)
    turns[0] = HistoryTurn(
        "m0",
        "user",
        "watch this",
        attachments=(
            PromptAttachment("clip-id", "video", "clip.mov", "video/quicktime", 12345, None),
            PromptAttachment("photo-id", "image", "photo.jpg", "image/jpeg", 678, None),
        ),
    )
    window = build_history(turns, summary=None, summary_through=None)
    assert window.summary is not None
    assert "clip-id" in window.summary
    assert "clip.mov" in window.summary
    assert "cannot watch videos" in window.summary
    assert "photo-id" in window.summary


def test_mail_tools_leave_a_fixed_line_and_no_mail_text() -> None:
    """review-522-r1, finding 11: a reply's digest kept 240 characters of a
    read mail and 100 of a draft's addresses and subject in history."""
    digest = digest_tool_uses(
        [
            ToolUse("mail_search", '{"query": "invoice"}', '<mail nonce="n">\nfrom ayse@x</mail>'),
            ToolUse("mail_read", '{"ref": "m1.abc"}', "From: ayse@x\nSubject: Secret plan"),
            ToolUse("mail_draft", '{"to": ["bob@y"], "subject": "Raise"}', "Draft saved."),
            ToolUse("mail_read", '{"ref": "m1.def"}', "Mail took too long.", is_error=True),
        ]
    )
    assert digest == (
        "- mail_search -> searched Mail\n"
        "- mail_read -> read one mail\n"
        "- mail_draft -> saved a draft in Mail\n"
        "- mail_read -> error"
    )


def test_file_tool_digest_keeps_only_the_path_and_lengths() -> None:
    """Task 322 security review: raw file_write content, file_edit old/new
    and file_read results entered the stored tool record later turns read,
    and the cut could drop the closing file_content fence."""
    digest = digest_tool_uses(
        [
            ToolUse(
                "file_write",
                '{"path": "/Users/o/a.md", "content": "secret-content"}',
                "Created /Users/o/a.md (14 bytes).",
            ),
            ToolUse(
                "file_edit",
                '{"path": "/Users/o/a.md", "old": "old-secret", "new": "new-secret"}',
                "Edited /Users/o/a.md: replaced 1 occurrence(s).",
            ),
            ToolUse(
                "file_read",
                '{"path": "/Users/o/a.md", "offset": 1}',
                '/Users/o/a.md\n<file_content nonce="n">\nread-secret\n</file_content nonce="n">',
            ),
        ]
    )
    assert digest is not None
    assert "/Users/o/a.md" in digest
    assert "content_length=14" in digest and "old_length=10" in digest
    assert "new_length=10" in digest
    for secret in ("secret-content", "old-secret", "new-secret", "read-secret", "file_content"):
        assert secret not in digest
