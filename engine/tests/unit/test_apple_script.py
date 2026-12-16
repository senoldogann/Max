"""Unit tests for the ``apple_script`` tool and its gate (task 324).

A fake runner stands in for osascript, so validation, the gate
mapping, the environment filter and the result cap run on Linux.
"""

import asyncio
import sys
from collections.abc import Mapping

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.apple_script import (
    AppleScriptTools,
    ScriptLanguage,
    ScriptOutcome,
)
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolResult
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
