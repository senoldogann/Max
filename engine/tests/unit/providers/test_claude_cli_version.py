"""The minimum CLI version: too old refuses the run, new enough runs, unreadable runs on."""

import asyncio
import shlex
from pathlib import Path

import pytest

from maxd.json_logging import JsonFormatter
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, Done, Error, ProviderEvent, TextDelta, ToolCall, Usage
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.providers.claude_cli.parse import MINIMUM_CLAUDE_VERSION, format_cli_version

_FIXTURE = Path(__file__).parent / "fixtures" / "claude_reply_turns.jsonl"

_EXPECTED: list[ProviderEvent] = [
    TextDelta("I will "),
    TextDelta("check the notes."),
    ToolCall("fixture-tool-browser_navigate", "browser_navigate", "{}"),
    ToolCall("fixture-tool-browser_snapshot", "browser_snapshot", "{}"),
    TextDelta("\n\nThe weekly notes ", starts_turn=True),
    TextDelta("are ready."),
    Usage(8, 5, fresh_input_tokens=8),
    Done(),
]


def _fake_claude(tmp_path: Path, version_output: str) -> tuple[Path, Path]:
    """A stand-in ``claude``: it answers ``--version`` with ``version_output`` and
    otherwise records that it ran, then replays the reply-turns fixture."""
    marker = tmp_path / "ran"
    executable = tmp_path / "fake-claude"
    executable.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then '
        f"printf '%s\\n' {shlex.quote(version_output)}; exit 0; fi\n"
        f"touch {shlex.quote(str(marker))}\n"
        "cat >/dev/null\n"
        f"cat {shlex.quote(str(_FIXTURE))}\n",
        encoding="utf-8",
    )
    executable.chmod(0o700)
    return executable, marker


def _collect(executable: Path, tmp_path: Path) -> list[ProviderEvent]:
    provider = ClaudeSubscriptionProvider(executable, tmp_path)

    async def collect() -> list[ProviderEvent]:
        return [
            event
            async for event in provider.stream(
                [ChatMessage("user", "hello")], "", None, CLI_DEFAULT
            )
        ]

    return asyncio.run(collect())


def test_a_cli_below_the_minimum_is_refused_before_the_run(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # 2.1.6 is one release short: tool search became the default in 2.1.7, and Max's
    # runs name ToolSearch in --tools (task 343).
    executable, marker = _fake_claude(tmp_path, "2.1.6 (Claude Code)")
    assert _collect(executable, tmp_path) == [
        Error(
            "unavailable",
            "claude 2.1.6 is too old for Max; update Claude Code to "
            f"{format_cli_version(MINIMUM_CLAUDE_VERSION)} or newer "
            "with `claude update` and try again",
        )
    ]
    assert not marker.exists()
    record = next(record for record in caplog.records if record.msg == "claude_version_too_old")
    rendered = JsonFormatter().format(record)
    assert '"installed": "2.1.6"' in rendered
    assert f'"minimum": "{format_cli_version(MINIMUM_CLAUDE_VERSION)}"' in rendered


def test_a_cli_exactly_at_the_minimum_runs(tmp_path: Path) -> None:
    executable, marker = _fake_claude(
        tmp_path, f"{format_cli_version(MINIMUM_CLAUDE_VERSION)} (Claude Code)"
    )
    assert _collect(executable, tmp_path) == _EXPECTED
    assert marker.exists()


def test_a_cli_above_the_minimum_runs(tmp_path: Path) -> None:
    executable, marker = _fake_claude(tmp_path, "2.1.337 (Claude Code)")
    assert _collect(executable, tmp_path) == _EXPECTED
    assert marker.exists()


def test_a_cli_whose_version_cannot_be_read_runs_on(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    executable, marker = _fake_claude(tmp_path, "not a version")
    assert _collect(executable, tmp_path) == _EXPECTED
    assert marker.exists()
    assert any(record.msg == "claude_version_unchecked" for record in caplog.records)
