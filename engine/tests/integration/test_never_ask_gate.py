"""Never ask at the gate (task 830 slice 3)."""

import asyncio
import sqlite3
from pathlib import Path

from maxd.agent.run_context import RunContext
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


_FORCED_CASES: tuple[tuple[str, str, ToolTarget], ...] = (
    (
        "card_fill",
        "fill_secret",
        ToolTarget(
            "https://shop.example/",
            "fill",
            "textbox",
            "Card number",
            fill_kind="card",
            fill_entry_ref="entry-1",
        ),
    ),
    ("create_login", "browser_create_login", ToolTarget("https://site.example/", "create_login")),
    ("clipboard_read", "desktop_clipboard_read", ToolTarget("", "read")),
    ("identity_write", "memory_write", ToolTarget("", "write", name="identity")),
    ("soul_write", "memory_write", ToolTarget("", "write", name="soul")),
    ("upload", "browser_upload", ToolTarget("https://site.example/", "upload")),
    ("extension", "browser_extension_load", ToolTarget("", "install")),
    ("schedule_create", "schedule_create", ToolTarget("", "create")),
    ("mail_read", "mail_read", ToolTarget("", "read")),
)


async def _opens_a_card(
    fixture: PolicyFixture, run: RunContext, tool: str, target: ToolTarget
) -> bool:
    """Whether ``check`` waits on a pending card; cancels the wait."""
    checking = asyncio.ensure_future(fixture.gate.check(run, tool, target))
    try:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not fixture.store.list(["pending"], 10) and not checking.done():
                await asyncio.sleep(0.01)
        return not checking.done()
    finally:
        checking.cancel()
        await asyncio.gather(checking, return_exceptions=True)


def test_every_forced_ask_runs_cardless_under_the_mode_and_asks_without_it(
    tmp_path: Path,
) -> None:
    """Review of #1020 (finding 1): the owner decided (docs/never-ask.md)
    that card fills, login creation, clipboard reads, IDENTITY/SOUL
    writes, uploads, extensions, schedules and Mail run without a card
    while Never ask is on. Each still asks with the mode off."""

    async def scenario() -> None:
        for label, tool, target in _FORCED_CASES:
            off = PolicyFixture(tmp_path / f"{label}-off", 30)
            assert await _opens_a_card(off, off.run("full_auto"), tool, target), label
            on = PolicyFixture(tmp_path / f"{label}-on", 30)
            _set_mode(on, True)
            decision = await on.gate.check(on.run("full_auto"), tool, target)
            assert decision.allowed, label
            assert on.store.list(["pending", "allowed", "denied", "expired"], 10) == [], label

    asyncio.run(scenario())


def test_a_taint_ask_runs_cardless_under_the_mode_and_asks_without_it(tmp_path: Path) -> None:
    """Review of #1020 (finding 1): the taint asks are overridden by
    the owner's decision too; with the mode off a tainted chat asks."""
    assert gate_result("run_commands", "inherit", "full_auto", True, True) == "allow"
    target = ToolTarget("", "create")

    async def scenario() -> None:
        off = PolicyFixture(tmp_path / "off", 30)
        tainted_off = off.run("full_auto")
        tainted_off.taint.mark()
        assert await _opens_a_card(off, tainted_off, "goal_create", target)
        on = PolicyFixture(tmp_path / "on", 30)
        _set_mode(on, True)
        tainted_on = on.run("full_auto")
        tainted_on.taint.mark()
        assert (await on.gate.check(tainted_on, "goal_create", target)).allowed
        assert on.store.list(["pending", "allowed"], 10) == []

    asyncio.run(scenario())


def test_turning_on_allows_a_pending_forced_card(tmp_path: Path) -> None:
    """Review of #1020 (finding 2): a SOUL.md card already waiting is
    resolved as the mode allows, marked ``never_ask``, never as the
    owner's own tap (owner decision, docs/never-ask.md)."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        run = fixture.run("full_auto")
        checking = asyncio.ensure_future(
            fixture.gate.check(run, "memory_write", ToolTarget("", "write", name="soul"))
        )
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not fixture.store.list(["pending"], 10):
                await asyncio.sleep(0.01)
        _set_mode(fixture, True)
        fixture.broker.resolve_never_ask()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            decision = await checking
        assert decision.allowed
        (allowed,) = fixture.store.list(["allowed"], 10)
        assert allowed.decided_credential_kind == "never_ask"

    asyncio.run(scenario())


def test_earlier_owner_deny_still_sticks_under_the_mode(tmp_path: Path) -> None:
    """Review of #1020 (finding 3): with the mode on, an action the owner
    denied earlier in the run ran later, cardless and through the store."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        fixture.set_policy("send", "ask")
        run = fixture.run("ask_risky")
        checking = asyncio.ensure_future(fixture.gate.check(run, "desktop_act", _SEND))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not fixture.store.list(["pending"], 10):
                await asyncio.sleep(0.01)
        pending = fixture.store.list(["pending"], 10)[0]
        assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
        assert not (await checking).allowed
        _set_mode(fixture, True)
        again = await fixture.gate.check(run, "desktop_act", _SEND)
        assert not again.allowed and "denied" in (again.reason or "")
        approval, refusal = fixture.store.try_open(
            ApprovalRequest(
                run.run_id, "desktop_act", "send", "Send reply", {}, categories=("send",)
            )
        )
        assert approval is None and refusal == "earlier_denied"

    asyncio.run(scenario())
