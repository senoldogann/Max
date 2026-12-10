"""One-line chat titles and previews preserve everyday Unicode text."""

from maxd.store.conversation_text import display_title, message_preview


def test_title_uses_stored_title_or_first_user_line() -> None:
    assert display_title("My notes", "ignored") == "My notes"
    assert display_title(None, "  Çay\t ile 🐈\r\nLater") == "Çay ile 🐈"
    assert display_title(None, None) == "New chat"
    assert display_title(None, " \nLater") == "New chat"


def test_title_cut_prefers_a_word_boundary_and_stays_within_sixty() -> None:
    words = "çay 🐈 " * 9
    assert display_title(None, words + "unbreakable") == words.rstrip() + "…"
    assert display_title(None, "🐈" * 61) == "🐈" * 59 + "…"
    assert display_title(None, "ı" * 60) == "ı" * 60


def test_preview_collapses_all_lines_and_cuts_at_one_twenty() -> None:
    assert message_preview(None) is None
    assert message_preview("  günaydın\n\t🫖 ") == "günaydın 🫖"
    leading = "çığ " * 29
    assert message_preview(leading + "unbreakable") == leading.rstrip() + "…"
    assert message_preview("🫖" * 121) == "🫖" * 119 + "…"
