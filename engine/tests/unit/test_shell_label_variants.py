"""Defensive classifier and cleanup checks from review-531-r2 (task 630)."""

import asyncio
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest

from maxd.shell import classify as classify_module
from maxd.shell import quoting as quoting_module
from maxd.shell import runner as runner_module
from maxd.shell.classify import ShellKind, classify_shell, segment_words
from maxd.shell.job import Job
from maxd.shell.output import OutputWindow
from maxd.shell.quoting import for_shlex
from maxd.shell.runner import ShellRunner
from maxd.shell.sandbox import sandbox_profile
from maxd.shell.substitution import substitutions


@pytest.mark.parametrize(
    "output", ["--plist metadata.plist", "--pl metadata.plist", "--plist=metadata.plist"]
)
def test_mdls_file_output_needs_review(output: str) -> None:
    """Mac verification showed long output options create a file."""
    assert classify_shell(f"mdls {output} fixture.txt").kinds == {"run_commands"}


def test_plain_spotlight_metadata_remains_read_only() -> None:
    assert classify_shell("mdls -name kMDItemFSName fixture.txt").kinds == {"safe"}


@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize("blank", [" ", "\t"])
def test_plain_comment_ends_at_the_newline(shell: str, blank: str) -> None:
    """Only benign output is executed; the comment never owns the next line."""
    binary = shutil.which(shell)
    if binary is None:
        pytest.skip(f"{shell} is not installed")
    # Keep the proof independent of startup files and run only a fixed
    # local print. Do not send classifier inputs to a real shell.
    options = ["--noprofile", "--norc"] if shell == "bash" else ["-f"]
    source = f"printf first{blank}# owner's note\nprintf second"
    result = subprocess.run(
        [binary, *options, "-c", source], capture_output=True, text=True, timeout=10, check=True
    )
    assert result.stdout == "firstsecond"
    assert segment_words(source) == [["printf", "first"], ["printf", "second"]]


@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("printf first;(printf second)", "firstsecond"),
        ("printf first&&(printf second)", "firstsecond"),
        ("false||(printf second)", "second"),
        ("printf first|(printf second)", "second"),
    ],
)
def test_group_separators_agree_with_the_shell(shell: str, source: str, expected: str) -> None:
    """Compare only fixed, local print fixtures accepted by both shells."""
    binary = shutil.which(shell)
    if binary is None:
        pytest.skip(f"{shell} is not installed")
    options = ["--noprofile", "--norc"] if shell == "bash" else ["-f"]
    result = subprocess.run(
        [binary, *options, "-c", source], capture_output=True, text=True, timeout=10, check=True
    )
    assert result.stdout == expected
    segments = segment_words(source)
    assert segments is not None
    assert segments[-1] == ["printf", "second"]


@pytest.mark.parametrize("expression", ["(( #value ))", "$(( #value ))"])
def test_arithmetic_hash_does_not_consume_the_following_statement(expression: str) -> None:
    """Task 630: an arithmetic hash belongs to the expression, not a comment."""
    assert "printf tail" in for_shlex(f"printf {expression} ; printf tail")


@pytest.mark.parametrize("form", ['"$(printf fixture)"', '"`printf fixture`"'])
def test_comment_apostrophe_does_not_hide_a_later_substitution(form: str) -> None:
    """The ordinary comment and literal below cannot change the quote state."""
    source = f"printf before # owner's note\nprintf %s {form}\nprintf 'after'"
    assert substitutions(source) == ["printf fixture"]


@pytest.mark.parametrize(
    "source",
    [
        "print ${(e)value}",
        "print ${(%%)value}",
        "print ${(s:):e)value}",
        "print fixture*(e:'true':)",
        "print fixture*(+check)",
    ],
)
def test_runtime_evaluation_requires_both_sensitive_review_kinds(source: str) -> None:
    """Opaque runtime evaluation must not rely on generic command approval."""
    # These are inert classifier fixtures and are never executed.
    assert {"delete", "send"} <= classify_shell(source).kinds


@pytest.mark.parametrize("separator", [";", "|", "&&", "||", "&", "|&"])
def test_adjacent_group_open_keeps_its_own_command_word(
    separator: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lexer punctuation run must not become an argv word."""
    assert segment_words(f"printf outer{separator}(printf inner)") == [
        ["printf", "outer"],
        ["printf", "inner"],
    ]

    def fixture_delete(word: str, _args: list[str]) -> bool:
        return word == "fixture_mutation"

    monkeypatch.setattr(classify_module, "is_delete", fixture_delete)
    assert "delete" in classify_shell(f"printf outer{separator}(fixture_mutation)").kinds


def test_empty_function_group_is_not_a_command_word() -> None:
    assert segment_words("() { printf fixture }") == [["{", "printf", "fixture", "}"]]


@pytest.mark.parametrize("tainted", [False, True])
def test_macos_wrangler_preferences_are_sealed(tainted: bool, tmp_path: Path) -> None:
    home = tmp_path / "home"
    profile = sandbox_profile(home, tmp_path / "data", (), tainted=tainted)
    assert f'(subpath "{home}/Library/Preferences/.wrangler")' in profile


@pytest.mark.anyio
async def test_sync_job_cleanup_runs_even_when_anchor_lookup_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A failing auxiliary lookup must not leave the spawned job untracked."""

    async def hold_reader() -> None:
        await asyncio.Event().wait()

    reader = asyncio.create_task(hold_reader())
    job = Job(
        "fixture",
        cast("asyncio.subprocess.Process", SimpleNamespace(pid=17, returncode=None)),
        OutputWindow(),
        reader,
        0,
    )
    anchor_error = OSError("fixture: process information unavailable")

    def fail(_pid: int) -> None:
        raise anchor_error

    kill = AsyncMock(return_value=False)
    monkeypatch.setattr(ShellRunner, "_spawn", AsyncMock(return_value=job))
    monkeypatch.setattr(ShellRunner, "_kill_and_wait", kill)
    monkeypatch.setattr(runner_module, "find_anchor", fail)
    runner = ShellRunner.on_this_mac(tmp_path, tmp_path / "data")
    with pytest.raises(OSError, match="fixture: process information unavailable"):
        await runner.run("printf fixture", tmp_path, 1, False, False, lambda: True, "fixture")
    kill.assert_awaited_once_with(job)
    assert reader.done()


def test_stripping_never_discards_a_literal_command_body(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review-630-r1: a normalized view can be incomplete, so retain the original one."""

    def incomplete_view(_line: str) -> str:
        return "printf rewritten"

    monkeypatch.setattr(quoting_module, "without_comments", incomplete_view)
    assert substitutions('printf "%s" "$(printf fixture)"') == ["printf fixture"]


def test_a_stripped_command_view_cannot_turn_an_uncertain_line_safe() -> None:
    """Review-630-r1: a possible delimiter must not lower a raw view's review."""
    assert classify_shell("uniq fixture # more words").kinds == {"run_commands"}


def test_group_punctuation_in_a_literal_argument_preserves_the_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review-630-r1: quotes can make punctuation a literal filename pattern."""

    def inspect_find(
        arguments: list[str], _classify: Callable[[str], frozenset[ShellKind]]
    ) -> set[ShellKind]:
        if arguments == [".", "-name", "()", "-fixture-effect"]:
            return {"delete"}
        return set()

    monkeypatch.setattr(classify_module, "find_kinds", inspect_find)
    assert "delete" in classify_shell("find . -name '()' -fixture-effect").kinds


@pytest.mark.parametrize(
    "source",
    [
        "labels=(example bright)",
        "print ${labels[(example)]}",
        'print "${(@)labels}"',
        'print "${(j: e :)labels}"',
        "print ${(j:,:p@)labels}",
        "print example(echo|other)",
    ],
)
def test_inert_array_and_flag_syntax_does_not_claim_sensitive_effects(source: str) -> None:
    """Review-630-r1: data grouping and formatting are not runtime evaluation."""
    assert classify_shell(source).kinds == {"run_commands"}


@pytest.mark.parametrize(
    "source",
    [
        "print fixture*(Ne:'true':)",
        "print fixture*(N+check)",
        "print ${(s)x)e)labels}",
    ],
)
def test_documented_eval_modifiers_keep_full_review(source: str) -> None:
    """Review-630-r1: recognize executable qualifiers after inert modifiers."""
    assert {"delete", "send"} <= classify_shell(source).kinds
