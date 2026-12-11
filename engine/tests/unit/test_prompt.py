"""Unit tests for the pure system prompt builder."""

from maxd.agent.prompt import (
    OWNER_LANGUAGE_INSTRUCTION,
    TOOL_FREE_BASE_PROMPT,
    base_system_prompt,
    build_system_prompt,
)

BASE_SYSTEM_PROMPT = base_system_prompt("claude-subscription")


def test_build_system_prompt_wraps_soul_and_memory_after_the_base() -> None:
    prompt = build_system_prompt("Base.\n", "Be kind.\n", "Likes tea.\n")
    assert prompt == "Base.\n\n<soul>\nBe kind.\n</soul>\n\n<memory>\nLikes tea.\n</memory>\n"


def test_build_system_prompt_keeps_empty_sections_delimited() -> None:
    prompt = build_system_prompt(BASE_SYSTEM_PROMPT, "", "")
    assert prompt.startswith("You are Max")
    assert "<soul>\n\n</soul>" in prompt
    assert prompt.endswith("<memory>\n\n</memory>\n")


def test_the_base_prompt_says_how_max_works_before_the_soul() -> None:
    prompt = build_system_prompt(BASE_SYSTEM_PROMPT, "Be kind.\n", "")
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
    prompt = build_system_prompt(BASE_SYSTEM_PROMPT, "Be kind.\n", "Likes tea.\n")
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
