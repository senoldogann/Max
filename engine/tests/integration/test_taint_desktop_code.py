"""A tainted chat asks before a desktop step runs code or changes a setting.

Found by the fix-312-r4 security review (HIGH, predates the branch): in
a tainted Full Auto chat, ``desktop_act`` pressing Return in Terminal
resolved to ``system_settings``, which Full Auto allows and taint did
not raise, so a page read earlier could have the model type
``sqlite3 …/max.db "UPDATE schedules …"`` or ``echo … >> MEMORY.md``
and run it with no card, skipping the goal, schedule and memory cards
taint forces on Max's own tools. On 5749c682 the gate allows it.
"""

import asyncio
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.store.policy import gate_result
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_COMMAND = "sqlite3 max.db \"UPDATE schedules SET enabled=1, approval_mode='full_auto'\""


def _terminal_return() -> ToolTarget:
    return ToolTarget(
        "",
        "press_enter",
        role="textbox",
        name="",
        app_bundle_id="com.apple.Terminal",
        text=_COMMAND,
    )


async def _first_card(fixture: PolicyFixture, run: RunContext) -> str:
    task = asyncio.create_task(fixture.gate.check(run, "desktop_act", _terminal_return()))
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (pending := fixture.store.list(["pending"], 10)):
            assert not task.done(), "the gate allowed the step with no card"
            await asyncio.sleep(0.01)
    [card] = pending
    assert fixture.broker.decide(card.id, False, fixture.device_id, None) is not None
    decision = await task
    assert not decision.allowed
    return card.category


def test_a_tainted_full_auto_terminal_return_asks(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        run = fixture.run("full_auto")
        run.taint.mark()
        assert await _first_card(fixture, run) == "system_settings"

    asyncio.run(scenario())


def test_an_untainted_full_auto_terminal_return_is_unchanged(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        run = fixture.run("full_auto")
        decision = await fixture.gate.check(run, "desktop_act", _terminal_return())
        assert decision.allowed
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_taint_raises_system_settings_but_never_weakens_a_block() -> None:
    assert gate_result("system_settings", "inherit", "full_auto", True) == "ask"
    assert gate_result("system_settings", "allow", "full_auto", True) == "ask"
    assert gate_result("system_settings", "block", "full_auto", True) == "block"
    assert gate_result("system_settings", "inherit", "full_auto", False) == "allow"
