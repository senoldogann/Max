"""A run in progress takes the stricter of its start rule and the current
one (task 386, from the independent design review of task 367).

docs/permissions.md is the contract: the decision for an in-flight run
can narrow but not broaden, for every category and for the mode. A
loosening is written straight to the policy row here, standing in for
the proved PATCH (the proof path has its own tests); the gate, broker
and policy store are the real ones.
"""

import asyncio
import sqlite3
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.store.policy import CategoryId, Choice
from support.policy_fixture import PolicyFixture

_SEND = ToolTarget("https://mail.example/", "click", "button", "Send reply")
_MEMORY = ToolTarget("", "write", name="memory")


def _loosen(fixture: PolicyFixture, category: CategoryId, choice: Choice) -> None:
    """A proved loosening, written as the PATCH would commit it."""
    with sqlite3.connect(fixture.settings.database_path) as db:
        db.execute(
            f'UPDATE permission_policy SET "{category}" = ?, revision = revision + 1 WHERE id = 1',
            (choice,),
        )


def _conversation_of(fixture: PolicyFixture, run_id: str) -> str:
    with sqlite3.connect(fixture.settings.database_path) as db:
        row = db.execute("SELECT conversation_id FROM runs WHERE id = ?", (run_id,)).fetchone()
    assert row is not None
    return str(row[0])


def test_block_loosened_mid_run_still_refuses_this_run(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("memory", "block")
        run = fixture.run("full_auto")
        _loosen(fixture, "memory", "allow")
        refused = await fixture.gate.check(run, "memory_write", _MEMORY)
        assert not refused.allowed
        assert "Blocked by permissions: memory" in refused.reason
        # A run that starts after the loosening is allowed.
        assert (await fixture.gate.check(fixture.run("full_auto"), "memory_write", _MEMORY)).allowed

    asyncio.run(scenario())


def test_ask_loosened_mid_run_still_asks(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("send", "ask")
        run = fixture.run("full_auto")
        _loosen(fixture, "send", "allow")
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.category == "send"
        assert fixture.broker.decide(pending.id, True, fixture.device_id, None) is not None
        decision = await task
        assert decision.allowed
        # The approved step's live check does not refuse it for asking.
        assert decision.live is not None and decision.live() is None

    asyncio.run(scenario())


def test_allow_tightened_to_ask_mid_batch_refuses_remaining_steps(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        decision = await fixture.gate.check(run, "browser_act", _SEND)
        assert decision.allowed and decision.live is not None
        assert decision.live() is None
        fixture.set_policy("send", "ask")
        refusal = decision.live()
        assert refusal is not None
        assert refusal.kind == "permissions_changed"
        assert "call" in refusal.reason.lower() and "again" in refusal.reason.lower()
        # The next call opens a card instead of running.
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
        assert not (await task).allowed

    asyncio.run(scenario())


def test_mode_narrowed_mid_run_asks_for_risky_steps(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        decision = await fixture.gate.check(run, "browser_act", _SEND)
        assert decision.allowed and decision.live is not None
        with sqlite3.connect(fixture.settings.database_path) as db:
            db.execute(
                "UPDATE conversations SET approval_mode = 'ask_risky' WHERE id = ?",
                (_conversation_of(fixture, run.run_id),),
            )
        refusal = decision.live()
        assert refusal is not None and refusal.kind == "permissions_changed"
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.category == "send"
        assert fixture.broker.decide(pending.id, True, fixture.device_id, None) is not None
        assert (await task).allowed

    asyncio.run(scenario())


def test_mode_loosened_mid_run_does_not_broaden(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("ask_risky")
        with sqlite3.connect(fixture.settings.database_path) as db:
            db.execute(
                "UPDATE conversations SET approval_mode = 'full_auto' WHERE id = ?",
                (_conversation_of(fixture, run.run_id),),
            )
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.category == "send"
        assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
        assert not (await task).allowed

    asyncio.run(scenario())


def test_block_during_dispatch_gives_the_block_reason(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        decision = await fixture.gate.check(run, "browser_act", _SEND)
        assert decision.allowed and decision.live is not None
        fixture.set_policy("send", "block")
        refusal = decision.live()
        assert refusal is not None
        assert refusal.kind == "blocked"
        assert refusal.category == "send"
        assert "Blocked by permissions: send" in refusal.reason
        assert "This run has ended" not in refusal.reason
        assert decision.refusal("fallback") == refusal.reason
        # Narrowing also applies at once to the next check.
        refused = await fixture.gate.check(run, "browser_act", _SEND)
        assert not refused.allowed and "Blocked by permissions: send" in refused.reason

    asyncio.run(scenario())


def test_run_without_a_start_rule_refuses_categorized_tools(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = RunContext("no-start-rule", "full_auto", None, ConversationTaint(False))
        fixture.tokens.mint(run)
        refused = await fixture.gate.check(run, "memory_write", _MEMORY)
        assert not refused.allowed

    asyncio.run(scenario())
