"""fill_secret goes through the gate, and its approval text is redacted (task 310).

A fill can sign in, so the gate treats it as web browsing on the
top-level host: Ask mode asks, a per-host Block refuses. And the
approval card must never carry a filled secret: the target can hold
one (a page echo in a field name), so the summary, the details, the
title args and the card rows are all redacted through the run's
ledger before the owner is asked.
"""

import asyncio
import json
from pathlib import Path
from typing import cast

from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.broker import ApprovalAnswer, ApprovalBroker
from maxd.approvals.types import ApprovalRequest, ApprovalResolution
from support.policy_fixture import PolicyFixture

_SECRET = "s3cret-value-123"


class _CapturingBroker:
    """A broker that approves at once and keeps the request it was asked."""

    def __init__(self, answer: ApprovalResolution = "allowed") -> None:
        self.requests: list[ApprovalRequest] = []
        self.store = _AlwaysRunningStore()
        self.answer: ApprovalResolution = answer

    async def request(self, request: ApprovalRequest) -> ApprovalAnswer:
        self.requests.append(request)
        return ApprovalAnswer(self.answer)

    def take_cancelled_answer(self, run_id: str) -> ApprovalAnswer | None:
        return None

    def note_cancelled_answer(self, run_id: str, answer: ApprovalAnswer) -> None:
        pass


class _AlwaysRunningStore:
    # A path of its own, so the gate keeps the separate policy and
    # run-state reads instead of the one-database snapshot.
    database_path = Path("always-running.db")

    def is_running(self, run_id: str) -> bool:
        return True


def _gate(fixture: PolicyFixture) -> ApprovalGate:
    return ApprovalGate(cast(ApprovalBroker, _CapturingBroker()), fixture.tokens, fixture.policy)


def _target() -> ToolTarget:
    return ToolTarget("https://127.0.0.1/", "fill_secret", "textbox", "Password")


def test_a_web_browsing_block_refuses_a_fill(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        gate = _gate(fixture)
        run_context = fixture.run("full_auto")
        fixture.set_policy("web_browsing", "block")
        decision = await gate.check(run_context, "fill_secret", _target())
        assert not decision.allowed
        assert decision.reason.startswith("Blocked by permissions: web_browsing.")

    asyncio.run(run())


def test_a_web_browsing_ask_asks_about_a_fill(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        broker = _CapturingBroker()
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        run_context = fixture.run("full_auto")
        fixture.set_policy("web_browsing", "ask")
        decision = await gate.check(run_context, "fill_secret", _target())
        assert decision.allowed
        assert len(broker.requests) == 1
        assert broker.requests[0].category == "web_browsing"
        assert broker.requests[0].tool == "fill_secret"

    asyncio.run(run())


def test_the_approval_text_redacts_a_filled_secret(tmp_path: Path) -> None:
    """The card for a fill never shows the secret, even when the target names it."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        broker = _CapturingBroker()
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        run_context = fixture.run("full_auto")
        run_context.activity.add_secret(_SECRET)
        fixture.set_policy("web_browsing", "ask")
        target = ToolTarget(
            "https://127.0.0.1/",
            "fill_secret",
            "textbox",
            f"Password {_SECRET}",
            fill_entry_label=f"Shop {_SECRET}",
            fill_username=_SECRET,
            fill_field_ref="e5",
        )
        decision = await gate.check(run_context, "fill_secret", target)
        assert decision.allowed
        [request] = broker.requests
        assert _SECRET not in request.summary
        assert _SECRET not in json.dumps(request.target)
        assert _SECRET not in request.title_args.control
        assert _SECRET not in request.title_args.entry
        assert _SECRET not in request.title_args.username
        assert request.summary.startswith("Fill the saved password for Shop ")
        assert all(_SECRET not in row.value for row in request.details)

    asyncio.run(run())


def _card_target(
    host: str = "shop.example", ref: str = "vault_card1", frame_host: str | None = None
) -> ToolTarget:
    return ToolTarget.fill_secret(
        f"https://{host}/checkout",
        "textbox",
        "Card number",
        "Visa",
        None,
        "e5",
        kind="card",
        card_brand="visa",
        card_last4="4242",
        frame_host=frame_host,
        amount="€49.00",
        entry_ref=ref,
    )


def test_one_card_approval_covers_the_whole_field_set(tmp_path: Path) -> None:
    """Task 311: in full_auto a card fill asks once per run + merchant
    host + ref; expiry/CVC fills under that approval ask no more, a
    different host or card asks again, and a Payment Block landing after
    the approval still refuses without a card."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        broker = _CapturingBroker()
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        run_context = fixture.run("full_auto")
        first = await gate.check(run_context, "fill_secret", _card_target())
        assert first.allowed and len(broker.requests) == 1
        assert broker.requests[0].category == "payment"
        second = await gate.check(run_context, "fill_secret", _card_target())
        assert second.allowed and len(broker.requests) == 1
        other_host = await gate.check(run_context, "fill_secret", _card_target("other.example"))
        assert other_host.allowed and len(broker.requests) == 2
        fixture.set_policy("payment", "block")
        blocked = await gate.check(run_context, "fill_secret", _card_target())
        assert not blocked.allowed and len(broker.requests) == 2

    asyncio.run(run())


def test_a_denied_card_approval_blocks_further_card_fills(tmp_path: Path) -> None:
    """Task 311: deny (or timeout) blocks further card fills in the run,
    on any host, without asking again."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        broker = _CapturingBroker("denied")
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        run_context = fixture.run("full_auto")
        first = await gate.check(run_context, "fill_secret", _card_target())
        assert not first.allowed and len(broker.requests) == 1
        broker.answer = "allowed"
        second = await gate.check(run_context, "fill_secret", _card_target("other.example"))
        assert not second.allowed and len(broker.requests) == 1

    asyncio.run(run())


def test_pay_press_reasks_when_host_or_amount_changed(tmp_path: Path) -> None:
    """Task 311: after a card fill, a Pay press for a different amount
    or on a different host asks again even in full_auto; the approved
    amount on the approved host does not."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        broker = _CapturingBroker()
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        run_context = fixture.run("full_auto")
        assert (await gate.check(run_context, "fill_secret", _card_target())).allowed
        run_context.activity.add_card_filled_host("shop.example")
        same = ToolTarget("https://shop.example/checkout", "click", "button", "Pay €49.00")
        assert (await gate.check(run_context, "browser_act", same)).allowed
        assert len(broker.requests) == 1
        changed = ToolTarget("https://shop.example/checkout", "click", "button", "Pay €59.00")
        assert (await gate.check(run_context, "browser_act", changed)).allowed
        assert len(broker.requests) == 2
        other = ToolTarget("https://other.example/checkout", "click", "button", "Pay now")
        assert (await gate.check(run_context, "browser_act", other)).allowed
        assert len(broker.requests) == 3

    asyncio.run(run())


def test_a_card_approval_does_not_cover_another_frame(tmp_path: Path) -> None:
    """Review of #1018, finding 1: an approval for a field on the
    merchant page itself must not let the same card go into a
    payment-processor iframe the owner was never shown; the frame
    host is part of what one approval covers."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        broker = _CapturingBroker()
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        run_context = fixture.run("full_auto")
        assert (await gate.check(run_context, "fill_secret", _card_target())).allowed
        assert len(broker.requests) == 1
        stripe = _card_target(frame_host="js.stripe.com")
        assert (await gate.check(run_context, "fill_secret", stripe)).allowed
        assert len(broker.requests) == 2
        # The same frame again is covered, and so is expiry/CVC in it.
        assert (await gate.check(run_context, "fill_secret", stripe)).allowed
        assert len(broker.requests) == 2
        adyen = _card_target(frame_host="checkoutshopper-live.adyen.com")
        assert (await gate.check(run_context, "fill_secret", adyen)).allowed
        assert len(broker.requests) == 3

    asyncio.run(run())


def test_pay_press_reasks_when_an_amount_is_unknown(tmp_path: Path) -> None:
    """Review of #1018, finding 4: a Pay button that names no amount
    ("Place order"), or an approval that recorded none, must not let a
    changed total through in full_auto."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        broker = _CapturingBroker()
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        run_context = fixture.run("full_auto")
        assert (await gate.check(run_context, "fill_secret", _card_target())).allowed
        run_context.activity.add_card_filled_host("shop.example")
        assert len(broker.requests) == 1
        unnamed = ToolTarget("https://shop.example/checkout", "click", "button", "Place order")
        assert (await gate.check(run_context, "browser_act", unnamed)).allowed
        assert len(broker.requests) == 2

    asyncio.run(run())


def test_pay_press_reasks_when_the_approval_recorded_no_amount(tmp_path: Path) -> None:
    """Review of #1018, finding 4: the card was approved with the amount
    "not shown", so no Pay press can be compared against it."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        broker = _CapturingBroker()
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        run_context = fixture.run("full_auto")
        run_context.activity.approve_card("shop.example", "vault_card1", None, None)
        run_context.activity.add_card_filled_host("shop.example")
        press = ToolTarget("https://shop.example/checkout", "click", "button", "Pay €4900.00")
        assert (await gate.check(run_context, "browser_act", press)).allowed
        assert len(broker.requests) == 1

    asyncio.run(run())
