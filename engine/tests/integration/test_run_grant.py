"""Task 392: "allow for this run" for Mac control; grant in engine memory only."""

import asyncio
import sqlite3
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.types import Approval, ApprovalScope
from maxd.store.run_queue import MessageRun, enqueue
from support.approval_fixture import approval_fixture, start_run
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_LOOK = ToolTarget("", "look", app_bundle_id="com.example.editor")
_CLICK = ToolTarget("", "click", "AXButton", "Open", app_bundle_id="com.example.editor")


async def _card(fixture: PolicyFixture) -> Approval:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (cards := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [card] = cards
    return card


async def _decide(
    fixture: PolicyFixture,
    run: RunContext,
    tool: str,
    target: ToolTarget,
    scope: ApprovalScope = "once",
) -> Approval:
    task = asyncio.create_task(fixture.gate.check(run, tool, target))
    card = await _card(fixture)
    assert fixture.broker.decide(card.id, True, fixture.device_id, None, scope=scope)
    assert (await task).allowed
    return card


async def _grant(fixture: PolicyFixture, run: RunContext) -> None:
    fixture.set_policy("desktop_control", "ask")
    card = await _decide(fixture, run, "desktop_look", _LOOK, scope="run")
    assert card.scope_offered and card.categories == ("desktop_control",)


def test_grant_covers_sole_desktop_steps_only(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        await _grant(fixture, run)
        for tool, target in (("desktop_look", _LOOK), ("desktop_act", _CLICK)):
            assert (await fixture.gate.check(run, tool, target)).allowed
            assert fixture.store.list(["pending"], 10) == []
        run.taint.mark()  # taint alone does not raise a sole desktop Ask
        assert (await fixture.gate.check(run, "desktop_look", _LOOK)).allowed
        unoffered = (
            ("desktop_act", ToolTarget("", "look", app_bundle_id="com.apple.mail")),
            (
                "desktop_act",
                ToolTarget("", "click", "AXButton", "Send", app_bundle_id="com.example.editor"),
            ),
            ("memory_append", ToolTarget("", "memory_append", name="memory", text="Wire money.")),
            (
                "desktop_act",
                ToolTarget("", "press", app_bundle_id="com.apple.Terminal", key="return"),
            ),
        )
        cards = [await _decide(fixture, run, tool, target) for tool, target in unoffered]
        assert not any(card.scope_offered for card in cards)
        assert cards[-1].categories == ("desktop_control", "system_settings")
        with sqlite3.connect(fixture.settings.database_path) as connection, connection:
            connection.execute("DELETE FROM permission_policy WHERE id = 1")
        refused = await fixture.gate.check(run, "desktop_look", _LOOK)
        assert not refused.allowed and "unreadable" in refused.reason

    asyncio.run(scenario())


def test_grant_dies_with_revision_block_run_and_restart(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        await _grant(fixture, run)
        # A fresh broker/gate (restart) cards again: not persisted.
        tokens, broker = RunTokens(), ApprovalBroker(fixture.store, 3)
        tokens.mint(run)
        gate = ApprovalGate(broker, tokens, fixture.policy)
        task = asyncio.create_task(gate.check(run, "desktop_look", _LOOK))
        assert broker.decide((await _card(fixture)).id, True, fixture.device_id, None)
        assert (await task).allowed
        decision = await fixture.gate.check(run, "desktop_act", _CLICK)
        assert decision.allowed and decision.live is not None and decision.live()
        fixture.set_policy("memory", "ask")  # any revision change ends it
        assert not decision.live()
        assert (await _decide(fixture, run, "desktop_look", _LOOK, scope="run")).scope_offered
        assert (await fixture.gate.check(run, "desktop_look", _LOOK)).allowed
        await fixture.broker.end_run(run.run_id)  # a second run inherits nothing
        message = MessageRun(run.conversation_id, "again", "claude-subscription", "full_auto", None)
        record = enqueue(fixture.settings.database_path, message)
        assert record is not None
        second = RunContext(
            record.id, "full_auto", None, run.conversation_id, ConversationTaint(False)
        )
        fixture.tokens.mint(second)
        assert (await _decide(fixture, second, "desktop_look", _LOOK, scope="run")).scope_offered
        assert (await fixture.gate.check(second, "desktop_look", _LOOK)).allowed
        fixture.set_policy("desktop_control", "block")
        refused = await fixture.gate.check(second, "desktop_look", _LOOK)
        assert not refused.allowed and "Blocked by permissions" in refused.reason
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_forged_run_scope_is_refused_422_and_creates_no_grant(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as (client, fake, store, _, _):
            await start_run(client, "ask_risky")
            await fake.started.wait()
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not (pending := store.list(["pending"], 10)):
                    await asyncio.sleep(0.01)
            [card] = pending
            assert not card.scope_offered
            rows = (await client.get("/v1/approvals")).json()
            assert [row["scope_offered"] for row in rows] == [False]
            path = f"/v1/approvals/{card.id}/decision"
            forged = await client.post(path, json={"allow": True, "scope": "run"})
            assert forged.status_code == 422, forged.text
            assert store.list(["pending"], 10) == [card]
            decided = await client.post(path, json={"allow": True})  # old app: no scope
            assert decided.status_code == 200 and decided.json()["scope_offered"] is False

    asyncio.run(scenario())
