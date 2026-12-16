"""Exact copy and provenance both have to match."""

from maxd.engine_message_copy import (
    IDEAS_PROMPT,
    IDEAS_READY,
    activity_outcome_kind,
    engine_message_kind,
)


def test_a_fixed_string_in_the_wrong_role_never_gets_a_hint() -> None:
    assert engine_message_kind("ideas", 1, "assistant", IDEAS_PROMPT) is None
    assert engine_message_kind("ideas", 2, "user", IDEAS_READY) is None


def test_similar_or_missing_text_never_gets_a_hint() -> None:
    assert engine_message_kind("ideas", 1, "user", f" {IDEAS_PROMPT}") is None
    assert engine_message_kind("ideas", 2, "assistant", None) is None
    assert engine_message_kind("memory_tidy", 1, "user", "Tidy up memory") is None


def test_only_the_ideas_runs_fixed_outcome_gets_a_hint() -> None:
    """Task 684: the Mac inspector's activity row showed the stored
    outcome raw, so a Turkish screen read "Ideas are ready to review."
    under "Fikir üret". The outcome line carries the same copy hint
    the chat bubble and the list preview already carry."""
    assert activity_outcome_kind("ideas", IDEAS_READY) == "ideas_ready"
    # The same sentence from an owner's chat or a tidy run is model
    # text, never engine copy, and a failed ideas run's error outcome
    # is not the fixed reply either.
    assert activity_outcome_kind("literal", IDEAS_READY) is None
    assert activity_outcome_kind("memory_tidy", IDEAS_READY) is None
    assert activity_outcome_kind("ideas", "The provider failed.") is None
    assert activity_outcome_kind("ideas", None) is None
    assert activity_outcome_kind(None, IDEAS_READY) is None
