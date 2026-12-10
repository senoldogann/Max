"""Exact copy and provenance both have to match."""

from maxd.engine_message_copy import IDEAS_PROMPT, IDEAS_READY, engine_message_kind


def test_a_fixed_string_in_the_wrong_role_never_gets_a_hint() -> None:
    assert engine_message_kind("ideas", 1, "assistant", IDEAS_PROMPT) is None
    assert engine_message_kind("ideas", 2, "user", IDEAS_READY) is None


def test_similar_or_missing_text_never_gets_a_hint() -> None:
    assert engine_message_kind("ideas", 1, "user", f" {IDEAS_PROMPT}") is None
    assert engine_message_kind("ideas", 2, "assistant", None) is None
    assert engine_message_kind("memory_tidy", 1, "user", "Tidy up memory") is None
