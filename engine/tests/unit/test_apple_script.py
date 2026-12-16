"""Unit tests for the ``apple_script`` tool and its gate (task 324).

A fake runner stands in for osascript, so validation, the gate
mapping, the environment filter and the result cap run on Linux.
"""

import asyncio
import sqlite3
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.apple_script import (
    MAX_RESULT_BYTES,
    MAX_SCRIPT_CHARS,
    TIMEOUT_SECONDS,
    AppleScriptTools,
    ScriptLanguage,
    ScriptOutcome,
)
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.presentation import approval_presentation
from maxd.approvals.summary import approval_summary, target_details
from maxd.schedules.models import ApprovalMode
from maxd.store import ConversationStore, initialize_database
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate

_RUN = RunContext("apple-run", "full_auto", None, "fixture-chat", ConversationTaint(False))


class _FakeRunner:
    def __init__(self, outcome: ScriptOutcome | None = None) -> None:
        self.outcome = outcome or ScriptOutcome(0, b"4\n", b"")
        self.calls: list[tuple[ScriptLanguage, str, dict[str, str], float, str]] = []

    async def __call__(
        self,
        language: ScriptLanguage,
        script: str,
        env: Mapping[str, str],
        timeout_s: float,
        osascript: str,
    ) -> ScriptOutcome:
        self.calls.append((language, script, dict(env), timeout_s, osascript))
        return self.outcome


async def _mark_nothing(run: RunContext, tool: str) -> None:
    del run, tool


def _tools(
    runner: _FakeRunner,
    gate: object | None = None,
    environ: Mapping[str, str] | None = None,
    untrusted: object = _mark_nothing,
) -> AppleScriptTools:
    return AppleScriptTools(
        gate or FullAutoGate(),  # type: ignore[arg-type]
        runner,
        untrusted,  # type: ignore[arg-type]
        environ if environ is not None else {"HOME": "/Users/owner", "PATH": "/usr/bin:/bin"},
        # Any real executable: macOS has no /bin/true.
        osascript=sys.executable,
    )


def _call(tools: AppleScriptTools, arguments: JsonObject, run: RunContext = _RUN) -> ToolResult:
    return asyncio.run(tools.registry().call(run, "apple_script", arguments))


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"script": ""},
        {"script": "   \n\t"},
        {"script": "return 1", "language": "Python"},
        {"script": "return 1", "language": "applescript"},
        {"script": "x" * (MAX_SCRIPT_CHARS + 1)},
        {"script": "return 1", "timeout_s": 5},
        {"script": 42},
    ],
)
def test_invalid_arguments_are_refused_before_the_gate(arguments: JsonObject) -> None:
    runner = _FakeRunner()
    result = _call(_tools(runner), arguments)
    assert result.is_error
    assert "Give apple_script a script" in result.text
    assert runner.calls == []


def test_a_nul_byte_is_refused_before_the_gate() -> None:
    runner = _FakeRunner()
    result = _call(_tools(runner), {"script": "return \x00"})
    assert result.is_error and "NUL" in result.text
    assert runner.calls == []


def test_a_script_runs_with_the_filtered_environment() -> None:
    runner = _FakeRunner()
    environ = {
        "HOME": "/Users/owner",
        "PATH": "/usr/bin:/bin",
        "MAX_LOCAL_MCP_TOKEN": "a-long-token-value",
        "MAX_DATA_DIR": "/somewhere",
        "SOME_API_KEY": "another-secret-value",
    }
    result = _call(
        _tools(runner, environ=environ), {"script": "return 2 + 2", "language": "JavaScript"}
    )
    assert not result.is_error and "4" in result.text
    assert '<script_output nonce="' in result.text
    language, script, env, timeout_s, osascript = runner.calls[0]
    assert (language, script, osascript) == ("JavaScript", "return 2 + 2", sys.executable)
    assert timeout_s == TIMEOUT_SECONDS == 30.0
    assert not any(name.startswith("MAX_") for name in env)
    assert "SOME_API_KEY" not in env
    assert env["HOME"] == "/Users/owner"


def test_the_result_is_capped_at_16_kb() -> None:
    runner = _FakeRunner(ScriptOutcome(0, b"x" * (64 * 1024), b"", dropped_bytes=10))
    result = _call(_tools(runner), {"script": "return big"})
    assert len(result.text.encode()) <= MAX_RESULT_BYTES
    assert "cut at 16 KB" in result.text


def test_an_empty_result_says_so() -> None:
    result = _call(_tools(_FakeRunner(ScriptOutcome(0, b"", b""))), {"script": "beep"})
    assert "(the script returned nothing)" in result.text


def test_a_timeout_says_the_app_may_still_finish() -> None:
    runner = _FakeRunner(ScriptOutcome(None, b"", b"", timed_out=True))
    result = _call(_tools(runner), {"script": "delay 60"})
    assert result.is_error
    assert "did not finish within 30 seconds" in result.text
    assert "check before sending the script again" in result.text


def test_apple_script_marks_taint_after_the_gate_before_it_runs() -> None:
    # The conditional-taint rule (task 324): the gate reads the taint
    # the conversation already had, so the mark lands after the gate
    # allows and before osascript starts, never after the result.
    order: list[str] = []

    class _Gate:
        async def check(self, run: RunContext, tool: str, target: ToolTarget) -> object:
            order.append(f"gate tainted={run.taint.is_set()}")
            return await FullAutoGate().check(run, tool, target)

        def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
            return False

    async def mark(run: RunContext, tool: str) -> None:
        order.append("mark")
        run.taint.mark()

    class _Runner(_FakeRunner):
        async def __call__(self, *args: object) -> ScriptOutcome:  # type: ignore[override]
            order.append("run")
            return ScriptOutcome(0, b"ok", b"")

    run = RunContext("apple-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    result = _call(_tools(_Runner(), gate=_Gate(), untrusted=mark), {"script": "x"}, run)
    assert not result.is_error
    assert order == ["gate tainted=False", "mark", "run"]
    assert run.taint.is_set()


def test_a_failed_taint_mark_means_the_script_does_not_run() -> None:
    async def mark(run: RunContext, tool: str) -> None:
        raise OSError("database is locked")

    runner = _FakeRunner()
    result = _call(_tools(runner, untrusted=mark), {"script": "x"})
    assert result.is_error and "was not run" in result.text
    assert runner.calls == []


def test_the_card_and_summary_show_the_whole_script() -> None:
    script = 'tell application "Notes"\n\tmake new note\nend tell'
    target = ToolTarget("", "apple_script", name="AppleScript", command=script)
    card = approval_presentation("apple_script", "run_commands", target)
    shown = " ".join(detail.value for detail in card.details)
    assert "AppleScript" in shown and "tell application" in shown
    assert "⏎" in shown  # the newline is a visible marker, never collapsed
    assert "Run commands" in shown and "Send and Delete" in shown
    summary = approval_summary("run_commands", target_details(target))
    assert summary.startswith("Run commands:") and "make new note" in summary


def _real_gate(
    tmp_path: Path, mode: ApprovalMode, tainted: bool
) -> tuple[ApprovalGate, ApprovalStore, RunContext, Path]:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    tokens = RunTokens()
    run = RunContext("apple-run", mode, None, "fixture-chat", ConversationTaint(tainted))
    tokens.mint(run)
    conversation = ConversationStore(database).create_conversation("apple")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            (run.run_id, conversation.id, "running", "2026-12-15T00:00:00+00:00"),
        )
    store = ApprovalStore(database)
    gate = ApprovalGate(ApprovalBroker(store, 0.2), tokens, PolicyStore(database))
    return gate, store, run, database


# (mode, tainted, stored choice, outcome): the union is run_commands
# (primary), send and delete, with no always-ask (task 324).
_GATE_CASES = [
    ("full_auto", False, None, "runs"),
    ("full_auto", True, None, "asks"),
    ("ask_risky", False, None, "asks"),
    ("full_auto", True, ("run_commands", "allow"), "asks"),
    ("full_auto", False, ("send", "ask"), "asks"),
    ("full_auto", False, ("run_commands", "block"), "blocked:run_commands"),
    ("full_auto", False, ("send", "block"), "blocked:send"),
    ("full_auto", False, ("delete", "block"), "blocked:delete"),
]


@pytest.mark.parametrize(("mode", "tainted", "choice", "outcome"), _GATE_CASES)
def test_the_gate_governs_a_script_by_the_union(
    tmp_path: Path,
    mode: ApprovalMode,
    tainted: bool,
    choice: tuple[str, str] | None,
    outcome: str,
) -> None:
    gate, store, run, database = _real_gate(tmp_path, mode, tainted)
    if choice is not None:
        category, stored = choice
        if stored == "allow":
            # Stored directly: patch() refuses loosening without proof.
            with sqlite3.connect(database) as connection:
                connection.execute(
                    f'UPDATE permission_policy SET "{category}" = ? WHERE id = 1', (stored,)
                )
        else:
            PolicyStore(database).patch(category, stored, 1)  # type: ignore[arg-type]
    runner = _FakeRunner()
    result = _call(
        _tools(runner, gate=gate), {"script": 'tell application "Notes" to count notes'}, run
    )
    if outcome == "runs":
        assert not result.is_error and len(runner.calls) == 1
        assert store.list(("pending", "allowed", "denied", "expired"), 10) == []
    elif outcome == "asks":
        assert result.is_error and runner.calls == []  # card expired unanswered
        rows = store.list(("expired",), 10)
        assert len(rows) == 1
        assert rows[0].category == "run_commands"
        # The stored row carries the whole union, primary first-class.
        assert rows[0].categories == ("send", "delete", "run_commands")
        assert "count notes" in rows[0].summary
    else:
        assert result.is_error and runner.calls == []
        assert f"Blocked by permissions: {outcome.removeprefix('blocked:')}" in result.text
        assert store.list(("pending", "allowed", "denied", "expired"), 10) == []
