"""Feed summaries stay short without cutting a word when possible."""

from maxd.feed import feed_summary


def test_summary_collapses_whitespace_and_keeps_unicode() -> None:
    assert feed_summary("  Çay\n ile\t kek 🫖 ") == "Çay ile kek 🫖"


def test_summary_caps_an_overlong_reply() -> None:
    start = "gün " * 69
    assert feed_summary(start + "tomorrow") == start.rstrip() + "…"
    assert feed_summary("🫖" * 281) == "🫖" * 279 + "…"
