"""Unit tests for the pure system prompt builder."""

from maxd.agent.prompt import BASE_SYSTEM_PROMPT, build_system_prompt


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
