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
