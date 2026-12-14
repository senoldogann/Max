"""PROMPT_VERSION is a deterministic, opaque id of the prompt template text."""

from maxd.agent.prompt_version import PROMPT_VERSION, prompt_template_text, prompt_version


def test_prompt_version_is_deterministic_and_in_the_positive_63_bit_range() -> None:
    text = prompt_template_text()
    assert prompt_version(text) == PROMPT_VERSION
    assert prompt_version(text) == prompt_version(text)
    assert (1 << 62) <= PROMPT_VERSION < (1 << 63)


def test_prompt_version_changes_when_the_template_text_changes() -> None:
    text = prompt_template_text()
    assert prompt_version(text) != prompt_version(text + "changed")
    assert prompt_version(text) != prompt_version("changed" + text)


def test_template_text_exercises_the_memory_transforms() -> None:
    text = prompt_template_text()
    assert "&lt;" in text
    assert "bytes of MEMORY.md omitted: over the 16 KiB prompt budget" in text
