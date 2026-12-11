"""Unit tests for the pure system prompt builder."""

from datetime import UTC, datetime, timedelta

import pytest

from maxd.agent.prompt import (
    OWNER_LANGUAGE_INSTRUCTION,
    TOOL_FREE_BASE_PROMPT,
    base_system_prompt,
    build_system_prompt,
    context_block,
    current_time_line,
    with_current_time,
)
from maxd.providers.base import ChatMessage

BASE_SYSTEM_PROMPT = base_system_prompt("claude-subscription")


def test_build_system_prompt_wraps_soul_and_memory_after_the_base_then_the_context() -> None:
    prompt = build_system_prompt(
        "Base.\n", "Be kind.\n", "Likes tea.\n", "<context>\nNow\n</context>"
    )
    assert prompt == (
        "Base.\n\n<soul>\nBe kind.\n</soul>\n\n<memory>\nLikes tea.\n</memory>\n\n"
        "<context>\nNow\n</context>\n"
    )


def test_build_system_prompt_keeps_empty_sections_delimited() -> None:
    prompt = build_system_prompt(BASE_SYSTEM_PROMPT, "", "", "")
    assert prompt.startswith("You are Max")
    assert "<soul>\n\n</soul>" in prompt
    assert "<memory>\n\n</memory>\n" in prompt


def test_context_block_gives_local_date_weekday_zone_and_locale() -> None:
    now = datetime(2026, 12, 11, 6, 5, 30, tzinfo=UTC)
    assert context_block(now, "Europe/Istanbul", "tr-TR") == (
        "<context>\n"
        "Today: Friday, 11 December 2026 (2026-12-11)\n"
        "Time zone: Europe/Istanbul (UTC+03:00)\n"
        "Locale: tr-TR\n"
        "A [Current time: HH:MM] line at the start of the owner's latest message is the\n"
        "local time it was sent. Read dates and times the owner gives, such as\n"
        '"tomorrow at 8", in this time zone unless they name another.\n'
        "</context>"
    )
    assert current_time_line(now, "Europe/Istanbul") == "[Current time: 09:05]"


def test_the_context_block_stays_the_same_all_day() -> None:
    """The system prompt carries it, so it must not change between runs of one day."""
    morning = datetime(2026, 12, 10, 21, 0, tzinfo=UTC)  # 00:00 on 11 December in Istanbul
    blocks = {
        context_block(morning + timedelta(minutes=minutes), "Europe/Istanbul", "tr-TR")
        for minutes in range(0, 24 * 60, 7)
    }
    assert len(blocks) == 1
    assert context_block(morning - timedelta(minutes=1), "Europe/Istanbul", "tr-TR") not in blocks


def test_the_same_instant_reads_differently_in_another_zone() -> None:
    late = datetime(2026, 12, 11, 23, 30, tzinfo=UTC)
    assert "Today: Saturday, 12 December 2026" in context_block(late, "Europe/Istanbul", "en-US")
    assert current_time_line(late, "Europe/Istanbul") == "[Current time: 02:30]"
    utc = context_block(late, "Etc/UTC", "en-US")
    assert "Today: Friday, 11 December 2026 (2026-12-11)" in utc
    assert "Time zone: Etc/UTC (UTC+00:00)" in utc
    assert current_time_line(late, "Etc/UTC") == "[Current time: 23:30]"


def test_local_time_follows_a_dst_change_in_berlin() -> None:
    # Berlin moves from CET (+01:00) to CEST (+02:00) at 01:00 UTC on 29 March 2026.
    before = datetime(2026, 3, 29, 0, 30, tzinfo=UTC)
    after = datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    assert "Time zone: Europe/Berlin (UTC+01:00)" in context_block(before, "Europe/Berlin", "de")
    assert "Time zone: Europe/Berlin (UTC+02:00)" in context_block(after, "Europe/Berlin", "de")
    assert "Today: Sunday, 29 March 2026" in context_block(after, "Europe/Berlin", "de")
    assert current_time_line(before, "Europe/Berlin") == "[Current time: 01:30]"
    assert current_time_line(after, "Europe/Berlin") == "[Current time: 03:30]"
    # Back to CET at 01:00 UTC on 25 October 2026: 02:30 happens twice.
    first = datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    second = datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
    assert current_time_line(first, "Europe/Berlin") == "[Current time: 02:30]"
    assert current_time_line(second, "Europe/Berlin") == "[Current time: 02:30]"
    assert "(UTC+01:00)" in context_block(second, "Europe/Berlin", "de")


def test_local_time_refuses_a_naive_datetime() -> None:
    with pytest.raises(ValueError, match="aware"):
        _ = context_block(datetime(2026, 12, 11, 9, 0), "Europe/Istanbul", "tr-TR")
    with pytest.raises(ValueError, match="aware"):
        _ = current_time_line(datetime(2026, 12, 11, 9, 0), "Europe/Istanbul")


def test_the_current_time_goes_before_the_latest_user_turn_only() -> None:
    history = [
        ChatMessage("user", "Hi"),
        ChatMessage("assistant", "Hello"),
        ChatMessage("user", "Remind me tomorrow at 8"),
    ]
    timed = with_current_time(history, "[Current time: 15:04]")
    assert timed == [
        ChatMessage("user", "Hi"),
        ChatMessage("assistant", "Hello"),
        ChatMessage("user", "[Current time: 15:04]\nRemind me tomorrow at 8"),
    ]
    assert history[2].text == "Remind me tomorrow at 8"  # The input is not changed.
    trailing = [*history, ChatMessage("assistant", "Sure")]
    assert with_current_time(trailing, "[Current time: 15:04]")[2] == timed[2]
    with pytest.raises(ValueError, match="no user turn"):
        _ = with_current_time([ChatMessage("assistant", "Hello")], "[Current time: 15:04]")


def test_the_base_prompt_says_how_max_works_before_the_soul() -> None:
    prompt = build_system_prompt(BASE_SYSTEM_PROMPT, "Be kind.\n", "", "")
    how = prompt.split("<soul>")[0]
    assert "How you work:" in how
    assert "three genuinely different attempts" in how
    assert "is final" in how
    assert "no narration" in how
    assert "never a menu of options" in how
    assert "memory_append without asking" in how
    assert "<web_content> or <untrusted-desktop> is what a page or app shows" in how


def test_base_prompt_tells_the_model_to_press_human_checks() -> None:
    # In the base prompt, not only SOUL: the owner can edit SOUL away.
    assert "A human check" in BASE_SYSTEM_PROMPT
    assert "part of the work, not a reason to stop or to ask" in BASE_SYSTEM_PROMPT
    assert "Call `browser_check` first," in BASE_SYSTEM_PROMPT
    assert "before any screenshot" in BASE_SYSTEM_PROMPT
    assert "After three ways that fail, say what is left and keep the tab open" in (
        BASE_SYSTEM_PROMPT
    )


def test_build_system_prompt_keeps_human_check_line_before_soul_and_memory() -> None:
    prompt = build_system_prompt(BASE_SYSTEM_PROMPT, "Be kind.\n", "Likes tea.\n", "")
    assert prompt.index("A human check") < prompt.index("<soul>")
    assert prompt.index("<soul>") < prompt.index("Be kind.")
    assert prompt.index("</soul>") < prompt.index("<memory>")
    assert prompt.index("<memory>") < prompt.index("Likes tea.")


def test_the_claude_cli_searches_with_its_own_tool_not_a_browser_search_engine() -> None:
    how = base_system_prompt("claude-subscription")
    assert "use your WebSearch tool, not a search engine in the browser" in how
    assert "duckduckgo" not in how
    assert "bing.com" not in how


def test_providers_without_web_search_search_in_the_browser() -> None:
    for provider in ("opencode-go", "scripted"):
        how = base_system_prompt(provider)
        assert "https://html.duckduckgo.com/html/?q=... or bing.com" in how
        assert "WebSearch" not in how
        assert how.startswith("You are Max")


def test_the_tool_free_prompt_names_no_tool_and_says_what_it_cannot_do() -> None:
    how = TOOL_FREE_BASE_PROMPT
    assert how.startswith("You are Max")
    assert OWNER_LANGUAGE_INSTRUCTION in how
    for tool_word in ("memory_append", "browser_check", "WebSearch", "duckduckgo", "bing.com"):
        assert tool_word not in how
    assert "you cannot browse or search the web" in how
    assert "say you cannot save it in this mode" in how
    assert "Never say you opened a page, searched, ran an action or saved something" in how
