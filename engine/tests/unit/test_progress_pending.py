"""A tool that is still waiting is never a repeat (task 339 review of 3c0a36fe).

The review found that the progress watchdog stopped healthy runs that were
only waiting: ``shell_poll`` of a background job that has printed nothing
yet returns the same header every time, and ``one_time_code`` before the
text arrives returns the same "wait for it and try again" answer, so the
fifth call ended the run as ``no_progress``. Those tools now mark such a
result ``pending`` on their ``ToolResult``, and the watchdog skips it. An
identical result that is not pending still stops the run.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.agent.progress import HistoryEntry, ObservedCall, ObservedResult, history_entry, observe
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.messages import MessagesTools
from maxd.agent.tools.progress_watch import observed_result
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.agent.tools.shell import ShellTools
from maxd.messages.codes import IncomingText
from maxd.messages.logic import Recipient, Thread
from maxd.shell.runner import ShellRunner
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
_HOST = "login.mybank.com"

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


def _run_context(name: str) -> RunContext:
    return RunContext(name, "full_auto", None, "fixture-chat", ConversationTaint(False))


async def _watched(
    run: RunContext, registry: ToolRegistry, name: str, arguments: JsonObject
) -> tuple[ToolResult, ToolResult]:
    """The tool's own result and what the watchdog made of it."""
    result = await registry.call(run, name, arguments)
    return result, observed_result(run, name, arguments, result, False)


def _kinds(steps: list[tuple[ObservedCall, ObservedResult]]) -> list[str]:
    history: tuple[HistoryEntry, ...] = ()
    kinds: list[str] = []
    for call, result in steps:
        kinds.append(observe(history, call, result).kind)
        history = (*history, history_entry(call, result))
    return kinds


# --- the pure rule ------------------------------------------------------------

_POLL = ObservedCall("shell_poll", {"job_id": "j1"})
_WAITING = ObservedResult(
    "[running as job j1; read it with shell_poll]", False, 0.0, False, pending=True
)


def test_identical_pending_results_never_escalate() -> None:
    """Task 339 review (finding 1): five identical polls gave
    ok, ok, nudge, ask, stop."""
    assert _kinds([(_POLL, _WAITING)] * 8) == ["ok"] * 8


def test_identical_results_that_are_not_pending_still_stop() -> None:
    """Task 339 review: the real loop detection stays."""
    done = ObservedResult("[exit 0 in 0.1s]", False, 0.0, False)
    assert _kinds([(_POLL, done)] * 5) == ["ok", "ok", "nudge", "ask", "stop"]


def test_a_pending_result_is_never_part_of_a_cycle() -> None:
    """Task 339 review: waiting between two checks, poll and look, is not a
    cycle either, even when both answers stay the same."""
    look = ObservedCall("memory_recall", {"query": "build"})
    nothing = ObservedResult("Nothing found.", False, 0.0, False)
    assert _kinds([(_POLL, _WAITING), (look, nothing)] * 4) == ["ok"] * 8


def test_pending_results_between_repeats_break_the_streak() -> None:
    """Task 339 review: a repeat counts only consecutive non-pending results."""
    done = ObservedResult("[exit 0 in 0.1s]", False, 0.0, False)
    steps = [(_POLL, done)] * 2 + [(_POLL, _WAITING)] + [(_POLL, done)] * 2
    assert _kinds(steps) == ["ok"] * 5


# --- shell_poll ----------------------------------------------------------------


def _shell(tmp_path: Path) -> ShellTools:
    helper = tmp_path / "fake-helper"
    helper.write_text(_FAKE_HELPER, encoding="utf-8")
    helper.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    data_dir = home / "Library/Application Support/Max"
    runner = ShellRunner(
        helper_path=lambda: str(helper),
        home=home,
        data_dir=data_dir,
        shell_path="/bin/sh",
        sandbox_exec="/usr/bin/sandbox-exec",
        login_env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
    )
    return ShellTools(FullAutoGate(), runner, home, data_dir, tainted=lambda _run: False)  # pyright: ignore[reportArgumentType]


async def _start(run: RunContext, registry: ToolRegistry, command: str) -> str:
    started = await registry.call(run, "shell_run", {"command": command, "background": True})
    assert not started.pending
    return started.text.split("job ")[1].split(";")[0]


def test_polling_a_silent_background_job_five_times_is_not_a_loop(tmp_path: Path) -> None:
    """Task 339 review (finding 1), the repro: shell_run ``sleep 120; echo
    done`` in the background, then shell_poll five times. The watchdog gave
    ok, ok, nudge, ask, stop and ended the run as no_progress."""
    tools = _shell(tmp_path)
    run = _run_context("pending-shell")

    async def scenario() -> list[tuple[ToolResult, ToolResult]]:
        registry = tools.registry()
        job_id = await _start(run, registry, "sleep 120; echo done")
        try:
            return [
                await _watched(run, registry, "shell_poll", {"job_id": job_id}) for _ in range(6)
            ]
        finally:
            await registry.call(run, "shell_kill", {"job_id": job_id})
            await tools.close()

    for result, watched in asyncio.run(scenario()):
        assert result.pending
        assert watched == result
    assert run.activity.stop_reason() is None


def test_polling_a_finished_job_five_times_still_stops(tmp_path: Path) -> None:
    """Task 339 review: a poll after the job ended is not pending, so the
    same answer five times still stops the run. The job prints nothing, as
    printed output is fenced with a new nonce on every poll."""
    tools = _shell(tmp_path)
    run = _run_context("finished-shell")

    async def scenario() -> list[tuple[ToolResult, ToolResult]]:
        registry = tools.registry()
        job_id = await _start(run, registry, "true")
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while (await registry.call(run, "shell_poll", {"job_id": job_id})).pending:
                await asyncio.sleep(0.02)
        try:
            return [
                await _watched(run, registry, "shell_poll", {"job_id": job_id}) for _ in range(5)
            ]
        finally:
            await tools.close()

    steps = asyncio.run(scenario())
    assert not any(result.pending for result, _ in steps)
    assert steps[-1][1].is_error
    assert run.activity.stop_reason() is not None


# --- one_time_code ---------------------------------------------------------------


class _Reader:
    def __init__(self, texts: tuple[IncomingText, ...]) -> None:
        self._texts = texts

    def incoming_since(self, since: datetime) -> tuple[IncomingText, ...]:
        return self._texts

    def threads(self, limit: int, per_thread: int) -> tuple[Thread, ...]:
        return ()

    def thread(self, chat_id: str, limit: int) -> Thread | None:
        return None


class _Sender:
    async def send(self, recipient: Recipient, text: str) -> None:
        raise AssertionError


class _Gate:
    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return True


async def _host(_run: RunContext) -> str:
    return _HOST


def _codes(run: RunContext, texts: tuple[IncomingText, ...]) -> list[tuple[ToolResult, ToolResult]]:
    tools = MessagesTools(
        _Gate(),  # pyright: ignore[reportArgumentType]
        _Reader(texts),
        _Sender(),  # pyright: ignore[reportArgumentType]
        page_host=_host,
        now=lambda: _NOW,
    )

    async def scenario() -> list[tuple[ToolResult, ToolResult]]:
        registry = tools.registry()
        return [await _watched(run, registry, "one_time_code", {}) for _ in range(6)]

    return asyncio.run(scenario())


def test_waiting_for_a_text_code_five_times_is_not_a_loop() -> None:
    """Task 339 review (finding 2): with no code yet, one_time_code returned
    the same "Wait for it and try again" text, and the fifth call stopped
    the login flow."""
    run = _run_context("pending-code")
    for result, watched in _codes(run, ()):
        assert result.pending
        assert "Wait for it and try again" in result.text
        assert watched == result
    assert run.activity.stop_reason() is None


def test_the_same_found_code_five_times_still_stops() -> None:
    """Task 339 review: a found code is an answer, not a wait, so asking for
    the same one again and again is still a loop."""
    run = _run_context("found-code")
    text = IncomingText(
        "Messages", "MyBank", _NOW - timedelta(minutes=1), "Your code 482913 @mybank.com"
    )
    steps = _codes(run, (text,))
    assert not any(result.pending for result, _ in steps)
    assert steps[4][1].is_error
    assert run.activity.stop_reason() is not None
