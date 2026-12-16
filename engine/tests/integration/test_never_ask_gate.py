"""Never ask at the gate (task 830 slice 3)."""

import asyncio
import sqlite3
from pathlib import Path

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.types import ApprovalRequest
from maxd.store.policy import gate_result
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_SEND = ToolTarget("https://mail.example/", "click", "button", "Send reply")


def _set_mode(fixture: PolicyFixture, on: bool) -> None:
    with sqlite3.connect(fixture.settings.database_path) as db:
        db.execute(
            "UPDATE permission_policy SET never_ask = ?, revision = revision + 1 WHERE id = 1",
            (1 if on else 0,),
        )


def test_gate_result_never_ask_turns_ask_into_allow_but_never_block() -> None:
    for choice in ("ask", "allow", "inherit"):
        assert gate_result("send", choice, "ask_risky", True, True) == "allow"
    assert gate_result("send", "block", "ask_risky", True, True) == "block"
    assert gate_result("send", "invalid", "full_auto", False, True) == "block"
    assert gate_result("send", "ask", "ask_risky", False, False) == "ask"


def test_mode_allows_ask_forced_and_refuses_instead_but_block_refuses(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("send", "ask")
        _set_mode(fixture, True)
        run = fixture.run("ask_risky")
        assert (await fixture.gate.check(run, "desktop_act", _SEND)).allowed
        # Forced ask and refuses-instead-of-asking both run, cardless.
        assert (await fixture.gate.check(run, "schedule_create", ToolTarget("", "create"))).allowed
        assert (await fixture.gate.check(run, "present_items", _SEND)).allowed
        assert fixture.store.list(["pending"], 10) == []
        assert not fixture.gate.asks_for_risk(run, "desktop_act", _SEND)
        fixture.set_policy("send", "block")
        refused = await fixture.gate.check(run, "desktop_act", _SEND)
        assert not refused.allowed and "Blocked by permissions" in (refused.reason or "")

    asyncio.run(scenario())


def test_live_basis_refuses_after_toggle_off_and_block_still_refuses(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("send", "ask")
        _set_mode(fixture, True)
        run = fixture.run("ask_risky")
        decision = await fixture.gate.check(run, "desktop_act", _SEND)
        assert decision.allowed and decision.live is not None
        assert decision.live()
        _set_mode(fixture, False)
        assert not decision.live()
        _set_mode(fixture, True)
        assert decision.live()
        fixture.set_policy("send", "block")
        assert not decision.live()
        assert decision.live_refusal is not None and decision.live_refusal() is not None

    asyncio.run(scenario())


def test_turning_on_resolves_pending_card_as_never_ask(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        fixture.set_policy("send", "ask")
        run = fixture.run("ask_risky")
        checking = asyncio.ensure_future(fixture.gate.check(run, "desktop_act", _SEND))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not fixture.store.list(["pending"], 10):
                await asyncio.sleep(0.01)
        _set_mode(fixture, True)
        fixture.broker.resolve_never_ask()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            decision = await checking
        assert decision.allowed and decision.live is not None and decision.live()
        _set_mode(fixture, False)
        assert not decision.live()
        rows = fixture.store.list(["allowed"], 10)
        assert len(rows) == 1 and rows[0].decided_credential_kind == "never_ask"
        assert rows[0].decided_by_device is None

    asyncio.run(scenario())


def test_try_open_recheck_resolves_allowed_under_the_mode(tmp_path: Path) -> None:
    fixture = PolicyFixture(tmp_path, 3)
    fixture.set_policy("send", "ask")
    _set_mode(fixture, True)
    run = fixture.run("ask_risky")
    approval, refusal = fixture.store.try_open(
        ApprovalRequest(run.run_id, "desktop_act", "send", "Send reply", {}, categories=("send",))
    )
    assert refusal is None and approval is not None
    assert approval.status == "allowed" and approval.decided_credential_kind == "never_ask"
    assert fixture.store.list(["pending"], 10) == []
