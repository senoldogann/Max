"""Reflection input edge cases: pasted shapes, caps, prompt budget (task 544)."""

from datetime import UTC, datetime, timedelta

from maxd.agent.tools.memory_edit import visible_keys
from maxd.memory.entries import derived_key, parse
from maxd.memory.reflection_input import (
    MessageIn,
    drop_pasted,
    is_pasted_paragraph,
    prompt_entries,
    select_input,
)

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


def test_pasted_paragraph_shapes() -> None:
    assert is_pasted_paragraph("```\ncode\n```")
    assert is_pasted_paragraph("---------- Forwarded message ---------\nhello there")
    assert is_pasted_paragraph("From: a@example.com\nSent: Monday\nSubject: Hi\nBody text")
    assert is_pasted_paragraph("> quoted line\n> another quoted line")
    assert is_pasted_paragraph("| a | b |\n| c | d |\n| e | f |\n| g | h |")
    assert is_pasted_paragraph(
        "2026-12-15 10:00:01 start\n2026-12-15 10:00:02 next\n"
        "2026-12-15 10:00:03 more\n2026-12-15 10:00:04 end"
    )
    assert is_pasted_paragraph("x" * 2001)
    assert is_pasted_paragraph(("word " * 220) + "see https://example.com/page")


def test_owner_paragraphs_are_kept() -> None:
    assert not is_pasted_paragraph("I moved to Tampere last month.")
    assert not is_pasted_paragraph("Kız kardeşim İzmir'de yaşıyor, her yaz gidiyoruz.")
    long_owner = " ".join(["Bugün ailemle uzun bir yürüyüş yaptık ve konuştuk."] * 15)
    assert len(long_owner) < 1000
    assert not is_pasted_paragraph(long_owner)
    # Long without a link or email is kept up to the bulk limit.
    assert not is_pasted_paragraph(" ".join(["kelime"] * 200))


def test_drop_pasted_keeps_owner_paragraphs_around_a_paste() -> None:
    text = "My sister lives in İzmir.\n\n```\npasted code\n```\n\nWe visit every summer."
    kept, dropped = drop_pasted(text)
    assert kept == "My sister lives in İzmir.\n\nWe visit every summer."
    assert dropped == 1


def test_fenced_paste_with_an_intro_line_never_reaches_the_prompt() -> None:
    # Independent review: no blank line between intro and fence used to
    # keep the whole paragraph, fenced text included.
    text = "Look at this:\n```\nMax is my main project now\n```\nThat was the paste."
    kept, dropped = drop_pasted(text)
    assert kept == "Look at this:\n\nThat was the paste."
    assert dropped == 1
    assert is_pasted_paragraph("intro\n```\ncode\n```")
    selection = select_input((msg(text, 1),), T0)
    assert all("main project" not in m.text for m in selection.messages)


def test_turkish_forwarded_mail_is_pasted() -> None:
    assert is_pasted_paragraph("---------- İletilen ileti ---------\nMerhaba")
    assert is_pasted_paragraph(
        "Kimden: biri@example.com\nGönderildi: Pazartesi\nKonu: Selam\nGövde"
    )
    assert is_pasted_paragraph("KİMDEN: biri@example.com\nKONU: Selam\nGövde")
    # One header-shaped line alone is still the owner's own text.
    assert not is_pasted_paragraph("Konu: yarınki toplantı, saat onda buluşalım.")


def test_same_timestamp_deferred_message_is_reselected_next_pass() -> None:
    # This test used to pin the opposite: it claimed the watermark is a
    # bare timestamp, so a caps-deferred message sharing the watermark's
    # exact timestamp is lost. That expectation was wrong — the stored
    # watermark is the (created_at, id) pair, so the old test pinned the
    # bug. With the pair threaded through, the deferred twin survives.
    messages = (msg("a" * 100, 1, id="a"), msg("deferred twin", 1, id="b"))
    first = select_input(messages, T0, max_bytes=110)
    assert first.deferred == 1
    assert first.examined_through == T0 + timedelta(minutes=1)
    assert first.examined_through_id == "a"
    assert first.examined_through is not None
    second = select_input(messages, first.examined_through, first.examined_through_id or "")
    assert [m.text for m in second.messages] == ["deferred twin"]
    assert second.examined_through_id == "b"
    assert second.deferred == 0


def test_selection_truncated_flag_for_logging() -> None:
    selection = select_input((msg("ş" * 100, 1),), T0, max_bytes=101)
    assert selection.truncated is True
    assert select_input((msg("short", 1),), T0).truncated is False


def test_prompt_entries_caps_at_the_budget_and_derives_copy_keys() -> None:
    lines = ["# Memory", "", "## Projects"]
    for index in range(600):
        lines.append(f"- Fact number {index} with some text. _said · 2026-12-01 · fact-{index}_")
    file_text = "\n".join(lines) + "\n"
    copy, saved, copy_keys = prompt_entries(
        file_text, frozenset({"fact-0", "fact-300", "fact-599"})
    )
    assert len(copy.encode("utf-8")) <= 16 * 1024
    assert "omitted" in copy
    assert copy_keys is not None
    assert "fact-0" in copy_keys and "fact-599" in copy_keys
    assert "fact-300" not in copy_keys  # cut middle: not handed to the model
    assert saved == ("fact-0", "fact-599")  # only visible saved keys named


def test_visible_keys_names_real_keys_of_a_cut_prompt_copy() -> None:
    """Regression (t3 msg 5430, task 544 slice 2 review): visible_keys
    parsed the shrunk prompt copy, whose ``_key_`` tails derive fresh
    ``l-`` keys, so a cut copy named no real key at all."""
    lines = ["# Memory", "", "- Loose note", "", "## Projects"]
    for index in range(600):
        lines.append(f"- Fact number {index} with some text. _said · 2026-12-01 · fact-{index}_")
    file_text = "\n".join(lines) + "\n"
    keys = visible_keys(file_text)
    assert keys is not None
    assert keys <= {entry.key for entry in parse(file_text).entries}
    assert {"fact-0", "fact-599", derived_key("Loose note")} <= keys
    assert "fact-300" not in keys  # cut middle: not handed to the model
    assert prompt_entries(file_text, frozenset())[2] == keys
    assert visible_keys("# Memory\n\n## Projects\n- Small. _said · 2026-12-01 · small_\n") is None
