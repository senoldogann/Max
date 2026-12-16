"""Unit tests for the shell tools, runner and gate mapping (task 321).

The runner tests spawn through a fake helper that drops the
``sandbox-exec`` words and execs the rest, so they run on Linux: what
they prove is the spawn shape, the output window, timeouts and jobs.
The real helper, sandbox and grant behaviour are the mac-marked
integration tests the lead runs.
"""

import asyncio
import os
import sqlite3
import stat
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.agent.tools.shell import ShellTools
from maxd.agent.tools.taint import tainting
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.presentation import approval_presentation
from maxd.shell.output import OutputWindow
from maxd.shell.runner import ShellRunner
from maxd.store import ConversationStore, initialize_database
from maxd.store.approvals import ApprovalStore
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_RUN = RunContext("current-run", "full_auto", None, "fixture-chat", ConversationTaint(False))

_FAKE_HELPER = """#!/usr/bin/env python3
import os
import sys

args = sys.argv[1:]
assert args[0] == "--", args
args = args[1:]
if os.path.basename(args[0]) == "sandbox-exec":
    args = args[3:]
os.execvp(args[0], args)
"""


def _helper(tmp_path: Path) -> Path:
    helper = tmp_path / "fake-helper"
    helper.write_text(_FAKE_HELPER, encoding="utf-8")
    helper.chmod(helper.stat().st_mode | stat.S_IXUSR)
    return helper


def _tools(
    tmp_path: Path,
    gate: object,
    login_env: dict[str, str] | None,
    tainted: bool,
) -> ShellTools:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    runner = ShellRunner(
        helper_path=lambda: str(_helper(tmp_path)),
        home=home,
        data_dir=home / "Library/Application Support/Max",
        shell_path="/bin/sh",
        sandbox_exec="/usr/bin/sandbox-exec",
        login_env=login_env
        if login_env is not None
        else {"HOME": str(home), "PATH": "/usr/bin:/bin"},
    )
    return ShellTools(
        gate,  # type: ignore[arg-type]
        runner,
        home,
        home / "Library/Application Support/Max",
        tainted=lambda run: tainted,
    )


def _call(tools: ShellTools, name: str, arguments: JsonObject) -> str:
    result = asyncio.run(tools.registry().call(_RUN, name, arguments))
    return result.text


def test_output_window_keeps_head_and_tail_with_a_marker() -> None:
    window = OutputWindow()
    window.feed(b"a" * (64 * 1024))
    window.feed(b"b" * (200 * 1024))
    rendered = window.render()
    assert rendered.startswith("a" * 100)
    assert rendered.endswith("b" * 100)
    assert "bytes omitted" in rendered
    assert window.dropped == 8 * 1024


def test_echo_runs_and_output_is_fenced(tmp_path: Path) -> None:
    tools = _tools(tmp_path, FullAutoGate(), None, tainted=False)
    text = _call(tools, "shell_run", {"command": "echo hello"})
    assert "[exit 0 in" in text
    assert "<shell_output nonce=" in text
    assert "hello" in text


def test_environment_is_filtered_and_secrets_are_masked(tmp_path: Path) -> None:
    login = {
        "HOME": str(tmp_path),
        "PATH": "/usr/bin:/bin",
        "MAX_LOCAL_MCP_TOKEN": "a-long-token-value",
        "VISIBLE": "yes",
    }
    tools = _tools(tmp_path, FullAutoGate(), login, tainted=False)
    text = _call(
        tools,
        "shell_run",
        {"command": 'echo "token=$MAX_LOCAL_MCP_TOKEN visible=$VISIBLE term=$TERM"'},
    )
    assert "token= visible=yes term=dumb" in text
    assert "a-long-token-value" not in text


def test_sudo_is_refused_before_the_gate(tmp_path: Path) -> None:
    class ExplodingGate(FullAutoGate):
        async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
            raise AssertionError("the gate must not be asked about sudo")

    tools = _tools(tmp_path, ExplodingGate(), None, tainted=False)
    result = asyncio.run(tools.registry().call(_RUN, "shell_run", {"command": "sudo ls"}))
    assert result.is_error
    assert "sudo is refused" in result.text


def test_without_a_helper_the_shell_is_unavailable(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    runner = ShellRunner(
        helper_path=lambda: None,
        home=home,
        data_dir=home / "Max",
        shell_path="/bin/sh",
        sandbox_exec="/usr/bin/sandbox-exec",
        login_env={},
    )
    tools = ShellTools(FullAutoGate(), runner, home, home / "Max", tainted=lambda run: False)
    result = asyncio.run(tools.registry().call(_RUN, "shell_run", {"command": "echo hi"}))
    assert result.is_error
    assert "unavailable" in result.text


def test_a_synchronous_run_times_out_and_is_killed(tmp_path: Path) -> None:
    tools = _tools(tmp_path, FullAutoGate(), None, tainted=False)
    text = _call(tools, "shell_run", {"command": "sleep 5", "timeout_s": 1})
    assert "[timed out after 1s and was killed]" in text


def test_background_job_polls_and_kills(tmp_path: Path) -> None:
    tools = _tools(tmp_path, FullAutoGate(), None, tainted=False)
    os.mkfifo(tmp_path / "hold-job", 0o600)

    async def scenario() -> tuple[str, str, str]:
        registry = tools.registry()
        started = await registry.call(
            _RUN,
            "shell_run",
            {
                "command": "echo started; cat hold-job",
                "cwd": str(tmp_path),
                "background": True,
            },
        )
        assert started.pending or "[running as job" in started.text
        job_id = started.text.split("job ")[1].split(";")[0]
        try:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while True:
                    polled = await registry.call(_RUN, "shell_poll", {"job_id": job_id})
                    assert polled.pending, polled.text
                    if "\nstarted\n" in polled.text:
                        break
                    await asyncio.sleep(0.01)
        finally:
            killed = await registry.call(_RUN, "shell_kill", {"job_id": job_id})
        return started.text, polled.text, killed.text

    started, polled, killed = asyncio.run(scenario())
    assert "[running as job" in started
    assert "[running as job" in polled
    assert "started" in polled
    assert "[exit" in killed


def test_an_unknown_job_is_an_error(tmp_path: Path) -> None:
    tools = _tools(tmp_path, FullAutoGate(), None, tainted=False)
    result = asyncio.run(tools.registry().call(_RUN, "shell_poll", {"job_id": "nope"}))
    assert result.is_error
    assert "No shell job" in result.text


def test_the_card_shows_the_whole_command() -> None:
    command = "rm " + "x" * 500
    target = ToolTarget(
        "", "shell_run", command=command, cwd="/Users/owner", shell_kinds=frozenset({"delete"})
    )
    presentation = approval_presentation("shell_run", "delete", target)
    shown = "".join(detail.value for detail in presentation.details if "Command" in detail.label)
    assert shown == command
    assert any(detail.label == "Folder" for detail in presentation.details)


def _real_gate(tmp_path: Path, mode: str) -> tuple[ApprovalGate, ApprovalStore, RunContext]:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    tokens = RunTokens()
    run = RunContext("shell-run", mode, None, "fixture-chat", ConversationTaint(False))  # type: ignore[arg-type]
    tokens.mint(run)
    conversation = ConversationStore(database).create_conversation("shell")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            (run.run_id, conversation.id, "running", "2026-12-14T00:00:00+00:00"),
        )
    store = ApprovalStore(database)
    broker = ApprovalBroker(store, 0.2)
    return ApprovalGate(broker, tokens, PolicyStore(database)), store, run


def _target(kind: str, tainted: bool) -> ToolTarget:
    return ToolTarget(
        "",
        "shell_run",
        command="rm file.txt",
        cwd="/Users/owner",
        shell_kinds=frozenset({kind}),  # type: ignore[arg-type]
        tainted=tainted,
    )


def test_a_safe_command_allows_in_a_clean_full_auto_chat(tmp_path: Path) -> None:
    gate, store, run = _real_gate(tmp_path, "full_auto")
    decision = asyncio.run(gate.check(run, "shell_run", _target("safe", tainted=False)))
    assert decision.allowed
    assert store.list(("pending", "allowed", "denied", "expired"), 10) == []


def test_a_safe_command_asks_in_a_tainted_chat(tmp_path: Path) -> None:
    # Lead decision on task 321: taint asks about every command, safe
    # ones included, in every mode.
    gate, store, run = _real_gate(tmp_path, "full_auto")
    run.taint.mark()
    decision = asyncio.run(gate.check(run, "shell_run", _target("safe", tainted=True)))
    assert not decision.allowed
    assert len(store.list(("expired",), 10)) == 1


def test_rm_asks_as_delete(tmp_path: Path) -> None:
    gate, store, run = _real_gate(tmp_path, "ask_risky")
    decision = asyncio.run(gate.check(run, "shell_run", _target("delete", tainted=False)))
    assert not decision.allowed  # the card expired unanswered
    rows = store.list(("expired",), 10)
    assert len(rows) == 1
    assert rows[0].category == "delete"
    assert "rm file.txt" in rows[0].summary


def test_osascript_asks_even_in_full_auto(tmp_path: Path) -> None:
    gate, store, run = _real_gate(tmp_path, "full_auto")
    decision = asyncio.run(gate.check(run, "shell_run", _target("always_ask", tainted=False)))
    assert not decision.allowed
    assert len(store.list(("expired",), 10)) == 1


def test_a_tainted_delete_asks_even_in_full_auto(tmp_path: Path) -> None:
    gate, store, run = _real_gate(tmp_path, "full_auto")
    run.taint.mark()
    decision = asyncio.run(gate.check(run, "shell_run", _target("delete", tainted=True)))
    assert not decision.allowed
    assert len(store.list(("expired",), 10)) == 1


def test_sudo_is_a_hard_deny_at_the_gate(tmp_path: Path) -> None:
    gate, store, run = _real_gate(tmp_path, "full_auto")
    decision = asyncio.run(gate.check(run, "shell_run", _target("refused", tainted=False)))
    assert not decision.allowed
    assert "sudo is refused" in decision.reason
    assert store.list(("pending", "allowed", "denied", "expired"), 10) == []


@pytest.mark.parametrize("tool", ["shell_run", "shell_poll", "shell_kill"])
@pytest.mark.parametrize("blocked", [False, True])
def test_served_shell_tools_use_run_commands_even_in_full_auto(
    tmp_path: Path, tool: str, blocked: bool
) -> None:
    """Task 687: the old wiring used System settings or bypassed command policy."""
    gate, store, run = _real_gate(tmp_path, "full_auto")
    if blocked:
        gate.policy.patch("run_commands", "block", gate.policy.read().revision)

    async def probe(context: RunContext, arguments: JsonObject) -> ToolResult:
        assert context.taint.is_stored()
        target = _target("safe", tainted=True) if tool == "shell_run" else ToolTarget("", tool)
        decision = await gate.check(context, tool, target)
        assert not decision.allowed
        return ToolResult(decision.reason, True)

    async def dispatch() -> ToolResult:
        return await tainting(ConversationTaintStore(store.database_path))(tool, probe)(run, {})

    result = asyncio.run(dispatch())
    if blocked:
        assert "Blocked by permissions: run_commands." in result.text
        assert store.list(("pending", "allowed", "denied", "expired"), 10) == []
    else:
        cards = store.list(("expired",), 10)
        assert len(cards) == 1
        assert cards[0].category == "run_commands"
