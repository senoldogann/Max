"""A tainted chat asks before a desktop step runs code or changes a setting.

Found by the fix-312-r4 security review (HIGH, predates the branch): in
a tainted Full Auto chat, ``desktop_act`` pressing Return in Terminal
resolved to ``system_settings``, which Full Auto allows and taint did
not raise, so a page read earlier could have the model type
``sqlite3 …/max.db "UPDATE schedules …"`` or ``echo … >> MEMORY.md``
and run it with no card, skipping the goal, schedule and memory cards
taint forces on Max's own tools. On 5749c682 the gate allows it.

The recheck-312-r4 verifier found two gaps in these tests: the target
was built by hand in a shape the real tool never produces, and a tainted
Ask Risky run with an explicit Allow (a hook run whose owner allows
system settings) was never checked. The targets now come from the real
``gate_target``.
"""

import asyncio
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.desktop import gate_target
from maxd.agent.tools.gate import ToolTarget
from maxd.desktop.input import Step
from maxd.desktop.service import Target
from maxd.desktop.view.nodes import ViewNode
from maxd.schedules.models import ApprovalMode
from maxd.store import connect
from maxd.store.policy import gate_result
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_COMMAND = "sqlite3 max.db \"UPDATE schedules SET enabled=1, approval_mode='full_auto'\""
_FIELD = ViewNode(5, 5, "AXTextArea", "", "shell", "", None, True, True, 0, ())


def _target(app: str, step: Step) -> ToolTarget:
    return gate_target(Target(app, step.action, _FIELD, None, 0, None), step)


def _terminal_return() -> ToolTarget:
    return _target("com.apple.Terminal", Step(action="press", ref="a5", key="return"))


def _terminal_typed_line() -> ToolTarget:
    return _target("com.apple.Terminal", Step(action="type", ref="a5", text=f"{_COMMAND}\n"))


def _script_editor_run() -> ToolTarget:
    return _target("com.apple.ScriptEditor2", Step(action="key_combo", key="cmd+r"))


_RUNS_CODE: dict[str, Callable[[], ToolTarget]] = {
    "terminal_return": _terminal_return,
    "terminal_typed_line": _terminal_typed_line,
    "script_editor_cmd_r": _script_editor_run,
}


def _set_policy(fixture: PolicyFixture, choice: str) -> None:
    fixture.policy.read()
    with closing(connect(fixture.settings.database_path)) as db, db:
        db.execute('UPDATE permission_policy SET "system_settings" = ? WHERE id = 1', (choice,))
    assert fixture.policy.read().choice_for("system_settings") == choice


async def _first_card(fixture: PolicyFixture, run: RunContext, target: ToolTarget) -> str:
    task = asyncio.create_task(fixture.gate.check(run, "desktop_act", target))
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (pending := fixture.store.list(["pending"], 10)):
            assert not task.done(), "the gate allowed the step with no card"
            await asyncio.sleep(0.01)
    [card] = pending
    assert fixture.broker.decide(card.id, False, fixture.device_id, None) is not None
    decision = await task
    assert not decision.allowed
    return card.category


@pytest.mark.parametrize("step", sorted(_RUNS_CODE))
@pytest.mark.parametrize("choice", ["inherit", "allow"])
@pytest.mark.parametrize("mode", ["full_auto", "ask_risky"])
def test_a_tainted_step_that_runs_code_asks(
    tmp_path: Path, mode: ApprovalMode, choice: str, step: str
) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        if choice != "inherit":
            _set_policy(fixture, choice)
        run = fixture.run(mode)
        run.taint.mark()
        assert await _first_card(fixture, run, _RUNS_CODE[step]()) == "system_settings"

    asyncio.run(scenario())


@pytest.mark.parametrize("step", sorted(_RUNS_CODE))
def test_an_untainted_full_auto_step_that_runs_code_is_unchanged(tmp_path: Path, step: str) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        run = fixture.run("full_auto")
        decision = await fixture.gate.check(run, "desktop_act", _RUNS_CODE[step]())
        assert decision.allowed
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_a_tainted_block_still_refuses_with_no_card(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        _set_policy(fixture, "block")
        run = fixture.run("full_auto")
        run.taint.mark()
        decision = await fixture.gate.check(run, "desktop_act", _terminal_return())
        assert not decision.allowed
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


@pytest.mark.parametrize("mode", ["full_auto", "ask_risky"])
def test_taint_raises_system_settings_but_never_weakens_a_block(mode: ApprovalMode) -> None:
    assert gate_result("system_settings", "inherit", mode, True) == "ask"
    assert gate_result("system_settings", "allow", mode, True) == "ask"
    assert gate_result("system_settings", "ask", mode, True) == "ask"
    assert gate_result("system_settings", "block", mode, True) == "block"
    assert gate_result("system_settings", "invalid", mode, True) == "block"
    assert gate_result("system_settings", "allow", mode, False) == "allow"
    assert gate_result("system_settings", "inherit", "full_auto", False) == "allow"
