"""The apple_script tool: argument checks, gate, taint and output (task 324)."""

import asyncio
import sqlite3
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.apple_script import AppleScriptTools
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import Gate
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.osascript import (
    MAX_OUTPUT_BYTES,
    MAX_SCRIPT_CHARS,
    ScriptLanguage,
    ScriptRun,
    capped_output,
    failure_message,
    script_environment,
)
from maxd.schedules.models import ApprovalMode
from maxd.store import ConversationStore, initialize_database
from maxd.store.approvals import ApprovalStore
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate

_RUN_ID = "script-run"


class _Runner:
    """Records each script and whether the run was tainted when it ran."""

    def __init__(self, outcome: ScriptRun) -> None:
        self._outcome = outcome
        self.ran: list[tuple[ScriptLanguage, str, float]] = []
        self.tainted_at_run: list[bool] = []
        self.run_context: RunContext | None = None

    async def run(self, language: ScriptLanguage, script: str, timeout_seconds: float) -> ScriptRun:
        self.ran.append((language, script, timeout_seconds))
        if self.run_context is not None:
            self.tainted_at_run.append(self.run_context.taint.is_set())
        return self._outcome


def _conversation_of(database: Path) -> str:
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT conversation_id FROM runs WHERE id = ?", (_RUN_ID,)
        ).fetchone()
    return str(row[0])


def _database(tmp_path: Path, tainted: bool) -> Path:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    conversation = ConversationStore(database).create_conversation("script")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            (_RUN_ID, conversation.id, "running", "2026-12-13T00:00:00+00:00"),
        )
    if tainted:
        ConversationTaintStore(database).mark_run(_RUN_ID)
    return database


def _real_gate(
    database: Path, mode: ApprovalMode, tainted: bool
) -> tuple[ApprovalGate, RunContext]:
    tokens = RunTokens()
    run = RunContext(_RUN_ID, mode, None, ConversationTaint(tainted))
    tokens.mint(run)
    broker = ApprovalBroker(ApprovalStore(database), 0.05)
    return ApprovalGate(broker, tokens, PolicyStore(database)), run


def _tools(gate: Gate, runner: _Runner, database: Path) -> AppleScriptTools:
    return AppleScriptTools(gate, runner, ConversationTaintStore(database))


def _call(tools: AppleScriptTools, run: RunContext, arguments: JsonObject) -> ToolResult:
    return asyncio.run(tools.run(run, arguments))


def _ok(stdout: bytes) -> ScriptRun:
    return ScriptRun(0, stdout, b"")


def test_bad_arguments_are_refused_before_the_gate(tmp_path: Path) -> None:
    database = _database(tmp_path, False)
    runner = _Runner(_ok(b"4\n"))
    gate, run = _real_gate(database, "ask_risky", False)
    tools = _tools(gate, runner, database)
    cases: tuple[JsonObject, ...] = (
        {"script": "return 2 + 2"},
        {"language": "AppleScript"},
        {"script": "return 2 + 2", "language": "Python"},
        {"script": "", "language": "AppleScript"},
        {"script": "   \n", "language": "AppleScript"},
        {"script": 4, "language": "AppleScript"},
        {"script": "return 1", "language": "AppleScript", "timeout": 90},
        {"script": "x" * (MAX_SCRIPT_CHARS + 1), "language": "AppleScript"},
        # A zero-width space, a direction override and a bell would hide
        # part of the script from the card.
        {"script": "return 1​", "language": "AppleScript"},
        {"script": "return ‮1", "language": "JavaScript"},
        {"script": "return 1\x07", "language": "AppleScript"},
    )
    for arguments in cases:
        result = _call(tools, run, arguments)
        assert result.is_error, arguments
    assert runner.ran == []
    assert gate.broker.store.list(("pending", "expired"), 10) == []
    assert not run.taint.is_set()


def test_newlines_and_tabs_are_allowed(tmp_path: Path) -> None:
    database = _database(tmp_path, False)
    runner = _Runner(_ok(b"4\n"))
    tools = _tools(FullAutoGate(), runner, database)
    run = RunContext(_RUN_ID, "full_auto", None, ConversationTaint(False))
    script = 'tell application "Notes"\n\treturn 2 + 2\nend tell'
    result = _call(tools, run, {"script": script, "language": "AppleScript"})
    assert not result.is_error, result.text
    assert runner.ran == [("AppleScript", script, 30.0)]
    assert "4" in result.text
    assert "<web_content" in result.text


def test_full_auto_runs_an_untainted_script_without_asking(tmp_path: Path) -> None:
    database = _database(tmp_path, False)
    runner = _Runner(_ok(b"4\n"))
    gate, run = _real_gate(database, "full_auto", False)
    result = _call(_tools(gate, runner, database), run, {"script": "2+2", "language": "JavaScript"})
    assert not result.is_error, result.text
    assert len(runner.ran) == 1
    assert gate.broker.store.list(("pending", "expired"), 10) == []


def test_a_tainted_conversation_asks_even_in_full_auto(tmp_path: Path) -> None:
    database = _database(tmp_path, True)
    runner = _Runner(_ok(b"4\n"))
    gate, run = _real_gate(database, "full_auto", True)
    script = 'tell application "Mail" to count messages of inbox\nreturn 1'
    result = _call(
        _tools(gate, runner, database), run, {"script": script, "language": "AppleScript"}
    )
    assert result.is_error
    assert runner.ran == []
    [card] = gate.broker.store.list(("expired",), 10)
    assert (card.tool, card.category) == ("apple_script", "run_commands")
    # The card shows the whole script, newline included.
    rows = {detail.label: detail.value for detail in card.details}
    assert rows["Script"] == script
    assert rows["Language"] == "AppleScript"


def test_ask_risky_asks_for_every_script(tmp_path: Path) -> None:
    database = _database(tmp_path, False)
    runner = _Runner(_ok(b""))
    gate, run = _real_gate(database, "ask_risky", False)
    result = _call(_tools(gate, runner, database), run, {"script": "1", "language": "JavaScript"})
    assert result.is_error
    assert runner.ran == []
    assert len(gate.broker.store.list(("expired",), 10)) == 1


def test_a_block_on_run_commands_refuses(tmp_path: Path) -> None:
    database = _database(tmp_path, False)
    policy = PolicyStore(database)
    policy.patch("run_commands", "block", policy.read().revision)
    runner = _Runner(_ok(b""))
    gate, run = _real_gate(database, "full_auto", False)
    result = _call(_tools(gate, runner, database), run, {"script": "1", "language": "JavaScript"})
    assert result.is_error
    assert "Blocked by permissions: run_commands" in result.text
    assert runner.ran == []


def test_an_allowed_script_taints_before_it_runs(tmp_path: Path) -> None:
    database = _database(tmp_path, False)
    runner = _Runner(_ok(b"a mail someone else wrote"))
    gate, run = _real_gate(database, "full_auto", False)
    runner.run_context = run
    result = _call(_tools(gate, runner, database), run, {"script": "1", "language": "JavaScript"})
    assert not result.is_error, result.text
    assert runner.tainted_at_run == [True]
    assert ConversationTaintStore(database).is_tainted(_conversation_of(database))


def test_a_refused_script_does_not_taint(tmp_path: Path) -> None:
    database = _database(tmp_path, False)
    policy = PolicyStore(database)
    policy.patch("run_commands", "block", policy.read().revision)
    gate, run = _real_gate(database, "full_auto", False)
    _ = _call(
        _tools(gate, _Runner(_ok(b"")), database), run, {"script": "1", "language": "JavaScript"}
    )
    assert not run.taint.is_set()


def test_a_failed_script_returns_its_error(tmp_path: Path) -> None:
    database = _database(tmp_path, False)
    runner = _Runner(
        ScriptRun(1, b"", b"execution error: Not authorized to send Apple events (-1743)")
    )
    run = RunContext(_RUN_ID, "full_auto", None, ConversationTaint(False))
    result = _call(
        _tools(FullAutoGate(), runner, database), run, {"script": "1", "language": "AppleScript"}
    )
    assert result.is_error
    assert "Automation" in result.text
    assert "-1743" in result.text


def test_output_is_cut_at_16_kb() -> None:
    text, cut = capped_output(("ş" * MAX_OUTPUT_BYTES).encode("utf-8"), MAX_OUTPUT_BYTES)
    assert cut
    assert len(text.encode("utf-8")) <= MAX_OUTPUT_BYTES
    assert set(text) == {"ş"}
    assert capped_output(b"4\n", MAX_OUTPUT_BYTES) == ("4\n", False)


def test_a_long_output_says_it_was_cut(tmp_path: Path) -> None:
    database = _database(tmp_path, False)
    runner = _Runner(_ok(b"x" * (MAX_OUTPUT_BYTES * 2)))
    run = RunContext(_RUN_ID, "full_auto", None, ConversationTaint(False))
    result = _call(
        _tools(FullAutoGate(), runner, database), run, {"script": "1", "language": "AppleScript"}
    )
    assert not result.is_error
    assert "cut at 16 KB" in result.text
    assert result.text.count("x") == MAX_OUTPUT_BYTES


def test_max_variables_are_dropped_from_the_environment() -> None:
    environ = {
        "PATH": "/usr/bin",
        "MAX_LOCAL_MCP_TOKEN": "secret",
        "MAX_DATA_DIR": "/x",
        "HOME": "/h",
    }
    assert script_environment(environ) == {"PATH": "/usr/bin", "HOME": "/h"}


def test_a_timeout_says_the_owner_may_need_to_allow_automation() -> None:
    message = failure_message(ScriptRun(None, b"", b""), 30.0)
    assert "30 s" in message
    assert "Automation" in message
