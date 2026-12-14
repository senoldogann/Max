"""Choosing the Claude model and effort: validation, overrides and CLI flags."""

import pytest

from maxd.model_choice import (
    CLI_DEFAULT,
    EFFORTS,
    ModelChoice,
    choice_arguments,
    resolve_choice,
    valid_effort,
    valid_model,
)


@pytest.mark.parametrize(
    "model",
    [
        "",
        "sonnet",
        "opus",
        "haiku",
        "claude-sonnet-4-5-20250929",
        "us.anthropic.claude-3:0",
        "openrouter/qwen@latest",
    ],
)
def test_a_model_is_an_alias_or_a_full_name(model: str) -> None:
    assert valid_model(model)


@pytest.mark.parametrize(
    "model",
    [" sonnet", "sonnet ", "so nnet", "opus;rm -rf", "-opus", "\n", "a" * 101],
)
def test_a_model_that_could_be_another_argv_word_is_refused(model: str) -> None:
    assert not valid_model(model)


def test_the_four_effort_levels_are_the_only_ones() -> None:
    assert all(valid_effort(level) for level in EFFORTS)
    assert not valid_effort("max")
    assert not valid_effort("")
    assert not valid_effort("HIGH")


def test_a_schedule_override_wins_and_an_absent_one_follows_the_settings() -> None:
    settings = ModelChoice("opus", "low")
    assert resolve_choice(settings, "haiku", "high") == ModelChoice("haiku", "high")
    assert resolve_choice(settings, None, None) == settings
    # An explicit override to the CLI's own choice is not "no override".
    assert resolve_choice(settings, "", "default") == CLI_DEFAULT


def test_the_cli_gets_a_flag_only_for_a_choice_the_owner_made() -> None:
    assert choice_arguments(CLI_DEFAULT) == []
    assert choice_arguments(ModelChoice("opus", "high")) == [
        "--model",
        "opus",
        "--effort",
        "high",
    ]
    assert choice_arguments(ModelChoice("", "medium")) == ["--effort", "medium"]
    assert choice_arguments(ModelChoice("haiku", "default")) == ["--model", "haiku"]
