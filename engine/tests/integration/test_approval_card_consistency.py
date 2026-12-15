"""An approval card always matches what the gate decided (task 424).

State machine audit (task 409), findings M29 and M30, both reproduced on
main: a category turned to Block between the gate's policy read and the
card opening still left a pending card the owner could allow, and asking
again in the same run was refused as "the owner did not approve" for a
question the owner never saw.
"""

import asyncio
from pathlib import Path

import pytest

from maxd.agent.tools import approval_gate
from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.types import Approval, ApprovalOpenRefusal, ApprovalRequest
from maxd.store.approvals import ApprovalStore
from maxd.store.gate_state import GateState
from maxd.store.site_rules import SiteRule
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_SEND = ToolTarget("https://mail.example/", "click", "button", "Send reply")
_SEND_OTHER = ToolTarget("https://mail.example/", "click", "button", "Send invoice")


async def _pending_card(fixture: PolicyFixture) -> Approval:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [card] = pending
    return card


def test_block_between_policy_read_and_card_opening_leaves_no_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M29: the Block lands after the gate read Ask, before the card opens."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        fixture.set_policy("send", "ask")
        run = fixture.run("full_auto")
        read = approval_gate.read_gate_state
        flipped = False

        def read_then_block(
            database_path: Path, run_id: str, rule: SiteRule | None = None
        ) -> GateState:
            # The gate's snapshot still says Ask; the owner's Block and the
            # card expiry that follows it land before the card is opened,
            # exactly as the policy route applies them. The gate reads
            # that snapshot through ``read_gate_state`` in a thread
            # (task 397), so the flip hangs off that read, not
            # ``PolicyStore.read``, which the gate no longer calls.
            nonlocal flipped
            state = read(database_path, run_id, rule)
            if not flipped:
                flipped = True
                fixture.set_policy("send", "block")
                fixture.broker.expire_category("send")
            return state

        monkeypatch.setattr(approval_gate, "read_gate_state", read_then_block)
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        try:
            # Wait until the check either finishes or leaves a card behind.
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not task.done() and not fixture.store.list(["pending"], 10):
                    await asyncio.sleep(0.01)
            assert fixture.store.list(["pending"], 10) == []
            decision = await asyncio.wait_for(task, HANG_GUARD_SECONDS)
            assert not decision.allowed
            assert "Blocked by permissions: send" in decision.reason
        finally:
            for card in fixture.store.list(["pending"], 10):
                fixture.broker.decide(card.id, False, fixture.device_id, None)
            if not task.done():
                task.cancel()

    asyncio.run(scenario())


def test_card_expired_before_the_waiter_registers_still_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M29: expiry between the row opening and the waiter registering.

    The pending row is committed before the broker registers its timed
    waiter, so a Block (or the run ending) in that window expires the row
    without finding a waiter to wake; the check must still answer instead
    of waiting out the approval timeout.
    """

    async def scenario() -> None:
        # The approval timeout outlasts the hang guard below, so only a
        # waiter that was actually answered finishes inside the guard;
        # waiting out the timeout cannot pass this test.
        fixture = PolicyFixture(tmp_path, HANG_GUARD_SECONDS + 30)
        fixture.set_policy("send", "ask")
        run = fixture.run("full_auto")
        store = fixture.store
        try_open = ApprovalStore.try_open

        def try_open_then_expire(
            self: ApprovalStore, request: ApprovalRequest, approval_id: str | None = None
        ) -> tuple[Approval | None, ApprovalOpenRefusal | None]:
            approval, refusal = try_open(self, request, approval_id)
            if approval is not None:
                store.expire(approval.id)
            return approval, refusal

        monkeypatch.setattr(ApprovalStore, "try_open", try_open_then_expire)
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        try:
            # The snapshot and the card open run in threads (task 397),
            # so yields alone do not let the check reach its wait; wait
            # for the answer itself, under the hang guard.
            decision = await asyncio.wait_for(task, HANG_GUARD_SECONDS)
            assert not decision.allowed
            assert fixture.store.list(["pending"], 10) == []
        finally:
            if not task.done():
                task.cancel()

    asyncio.run(scenario())


def test_second_overlapping_call_is_refused_truthfully(tmp_path: Path) -> None:
    """M30: one card at a time, and the second call says so."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        fixture.set_policy("send", "ask")
        run = fixture.run("full_auto")
        first = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        card = await _pending_card(fixture)
        second = await fixture.gate.check(run, "browser_act", _SEND_OTHER)
        assert not second.allowed
        assert "did not approve" not in second.reason
        assert "already waiting" in second.reason
        # Still exactly the first card; the second action was never shown.
        assert [pending.id for pending in fixture.store.list(["pending"], 10)] == [card.id]
        assert fixture.broker.decide(card.id, True, fixture.device_id, None) is not None
        assert (await first).allowed

        # Asking again after an allow opens its own card, and a denial of
        # that shown card is the owner's decision.
        third = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND_OTHER))
        card = await _pending_card(fixture)
        assert fixture.broker.decide(card.id, False, fixture.device_id, None) is not None
        denied = await third
        assert not denied.allowed and "did not approve" in denied.reason

        # After that denial no new card opens, and the refusal names the
        # earlier denial instead of a question the owner never saw.
        fourth = await fixture.gate.check(run, "browser_act", _SEND)
        assert not fourth.allowed
        assert "did not approve this" not in fourth.reason
        assert "earlier" in fourth.reason
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_asking_again_after_an_expired_card_is_refused_truthfully(tmp_path: Path) -> None:
    """M30: an expired card sticks, and the next refusal says why."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 0.2)
        fixture.set_policy("send", "ask")
        run = fixture.run("full_auto")
        expired = await fixture.gate.check(run, "browser_act", _SEND)
        assert not expired.allowed
        again = await fixture.gate.check(run, "browser_act", _SEND_OTHER)
        assert not again.allowed
        assert "did not approve this" not in again.reason
        assert "earlier" in again.reason and "expired" in again.reason
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())
