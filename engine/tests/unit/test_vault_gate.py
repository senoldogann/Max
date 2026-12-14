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
from maxd.approvals.types import ApprovalRequest
from support.policy_fixture import PolicyFixture

_SECRET = "s3cret-value-123"


class _CapturingBroker:
    """A broker that approves at once and keeps the request it was asked."""

    def __init__(self) -> None:
        self.requests: list[ApprovalRequest] = []
        self.store = _AlwaysRunningStore()

    async def request(self, request: ApprovalRequest) -> ApprovalAnswer:
        self.requests.append(request)
        return ApprovalAnswer("allowed")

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
