"""Reflection input selection: owner-only, caps, pasted paragraphs (task 544)."""

from datetime import UTC, datetime, timedelta

from maxd.memory.reflection_input import MessageIn, prompt_entries, select_input

T0 = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


def msg(
    text: str,
    minutes: int,
    role: str = "user",
    kind: str | None = None,
    id: str | None = None,
) -> MessageIn:
    return MessageIn(
        id=id if id is not None else f"id-{minutes:03d}",
        role=role,
        kind=kind,
        text=text,
        created_at=T0 + timedelta(minutes=minutes),
    )


def test_only_owner_messages_after_the_watermark() -> None:
    messages = (
        msg("before", 0),
        msg("at the watermark", 5),
        msg("assistant reply", 6, role="assistant"),
        msg("scheduled prompt", 7, kind="scheduled_event"),
        msg("I moved to Tampere.", 8),
    )
    # The watermark pair names the examined message at minute 5; the
    # bare timestamp alone no longer excludes its same-timestamp peers.
    selection = select_input(messages, T0 + timedelta(minutes=5), "id-005")
    assert [m.text for m in selection.messages] == ["I moved to Tampere."]
    assert selection.examined_through == T0 + timedelta(minutes=8)
    assert selection.examined_through_id == "id-008"
    assert selection.deferred == 0
    assert selection.owner_messages == (("I moved to Tampere.", T0 + timedelta(minutes=8)),)


def test_at_most_forty_messages_then_the_rest_defer() -> None:
    messages = tuple(msg(f"fact {index}", index + 1) for index in range(45))
    selection = select_input(messages, T0)
    assert len(selection.messages) == 40
    assert selection.deferred == 5
    assert selection.examined_through == T0 + timedelta(minutes=40)
    assert selection.examined_through_id == "id-040"


def test_byte_cap_stops_in_order_without_skipping_ahead() -> None:
    messages = (msg("a" * 100, 1), msg("b" * 100, 2), msg("c", 3))
    selection = select_input(messages, T0, max_bytes=150)
    assert [m.text for m in selection.messages] == ["a" * 100]
    assert selection.deferred == 2
    assert selection.examined_through == T0 + timedelta(minutes=1)


def test_byte_cap_counts_utf8_bytes() -> None:
    # 60 chars but 120 bytes: the second message defers on bytes, not chars.
    messages = (msg("ş" * 60, 1), msg("x" * 20, 2))
    selection = select_input(messages, T0, max_bytes=130)
    assert [m.text for m in selection.messages] == ["ş" * 60]
    assert selection.deferred == 1
    assert selection.examined_through == T0 + timedelta(minutes=1)


def test_first_message_alone_over_the_cap_is_truncated_not_deferred() -> None:
    messages = (msg("ş" * 100, 1), msg("later", 2))
    selection = select_input(messages, T0, max_bytes=101)
    assert len(selection.messages) == 1
    assert selection.messages[0].truncated is True
    assert len(selection.messages[0].text.encode("utf-8")) <= 101
    assert selection.deferred == 1
    assert selection.examined_through == T0 + timedelta(minutes=1)


def test_all_pasted_message_is_examined_so_the_watermark_can_pass_it() -> None:
    fenced = "```python\nprint('hello')\n```"
    messages = (msg(fenced, 1), msg("I like rye bread.", 2))
    selection = select_input(messages, T0)
    assert [m.text for m in selection.messages] == ["I like rye bread."]
    assert selection.dropped_paragraphs == 1
    assert selection.examined_through == T0 + timedelta(minutes=2)


def test_nothing_after_the_watermark_selects_nothing() -> None:
    selection = select_input((msg("old", 0),), T0, "id-000")
    assert selection.messages == ()
    assert selection.examined_through is None
    assert selection.examined_through_id is None
    assert selection.deferred == 0


def test_prompt_entries_shows_keys_and_chat_saved_keys_present() -> None:
    file_text = (
        "# Memory\n\n## Preferences\n"
        "- Prices in euros. _said · 2026-12-01 · prices-euros_\n"
        "- Short answers. _said · 2026-12-02 · short-answers_\n"
    )
    copy, saved, copy_keys = prompt_entries(file_text, frozenset({"short-answers", "gone-key"}))
    assert "- Prices in euros. _prices-euros_" in copy
    assert saved == ("short-answers",)
    assert copy_keys is None  # under the 16 KiB budget: nothing cut


def test_same_timestamp_deferred_message_is_selected_next_pass() -> None:
    # The (created_at, id) pair contract: caps defer by prefix, so the
    # third message at the watermark's exact timestamp survives to the
    # next pass instead of being skipped by a bare-timestamp watermark.
    messages = (
        msg("third", 5, id="c"),
        msg("first", 5, id="a"),
        msg("second", 5, id="b"),
    )
    first = select_input(messages, T0, max_messages=2)
    assert [m.text for m in first.messages] == ["first", "second"]
    assert first.examined_through == T0 + timedelta(minutes=5)
    assert first.examined_through_id == "b"
    assert first.deferred == 1
    assert first.examined_through is not None
    second = select_input(messages, first.examined_through, first.examined_through_id or "")
    assert [m.text for m in second.messages] == ["third"]
    assert second.examined_through_id == "c"
    assert second.deferred == 0
