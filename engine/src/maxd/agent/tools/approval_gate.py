"""Approvals, decided by the permission policy in every approval mode.

The gate reads the policy fresh on every check (docs/permissions.md): the applicable categories are
the tool's own category plus the resolved risk category, and Block beats Ask, which beats Allow,
across them. An explicit Ask or Block applies in Full Auto too; Inherit keeps the run's saved mode
deciding. A SOUL.md write, giving a page a file the run did not download, and a run download going
to another site (task 398) always ask unless blocked, and so does a memory, goal or schedule write
in a tainted conversation, which then carries the Memory category for that check (task 319). An
unreadable policy fails closed for categorized tools, and ``live`` re-reads the policy so a mid-run
Block refuses the next step of a multi-step act. Each check and each ``live`` reads the policy and
the run state in one statement on one connection, off the event loop, so a locked database never
blocks the loop (task 397).
"""

import asyncio
from collections.abc import Callable
from time import perf_counter

from maxd.agent.run_context import RunContext
from maxd.agent.taint import asks_when_tainted
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_card import ApprovalCard, build_card
from maxd.agent.tools.gate_categories import (
    always_asks,
    applicable_categories,
    blocked_reason,
    blocking_category,
    desktop_risks,
    line_category,
    never_asks,
    refuses_instead_of_asking,
    risk_category,
    shell_categories,
)
from maxd.agent.tools.gate_outcome import GateOutcome, hard_deny_text
from maxd.agent.tools.gate_refusals import RunLiveness, live_check, step_refusal
from maxd.approvals.broker import ApprovalAnswer, ApprovalBroker
from maxd.approvals.types import ApprovalOpenRefusal
from maxd.diagnostics.current import write_line
from maxd.diagnostics.lines import GateDecision as GateDecisionLine
from maxd.diagnostics.lines import GateReason
from maxd.step_refused import RefusalReason, StepRefusal
from maxd.store.gate_state import GateState, read_gate_state
from maxd.store.policy import (
    CategoryId,
    EffectiveResult,
    PolicyCorruptError,
    PolicyStore,
    gate_result,
)
from maxd.store.site_rules import SiteRule, site_rule_for
from maxd.tool_step_targets import record_approval_step, record_cancelled_approval_step
from maxd.tool_steps import ToolStepReason, note_step_refusal, utc_now_iso

#: The step reason each gate refusal records on the tool call it stopped.
_STEP_REASONS: dict[GateReason, ToolStepReason] = {
    "owner": "owner_denied",
    "block": "policy_blocked",
    "expired": "approval_expired",
    "already_asking": "already_asking",
    "policy_unreadable": "policy_unreadable",
    "ended": "run_ended",
    "hard_deny": "hard_denied",
}

_ENDED = "This run has ended. The action was not taken."


class ApprovalGate:
    def __init__(self, broker: ApprovalBroker, tokens: RunLiveness, policy: PolicyStore) -> None:
        self.broker = broker
        self.tokens = tokens
        self.policy = policy

    def _snapshot(self, run: RunContext, rule: SiteRule | None = None) -> GateState:
        """The policy and the run state, fresh, in one read.

        Both stores sit on the one engine database, so the read is one
        statement on one connection. A gate built over two databases
        (no production wiring does) keeps the separate reads rather
        than reading the run state from the policy's database.
        Synchronous: async callers run it in a thread.
        """
        if self.policy.database_path == self.broker.store.database_path:
            return read_gate_state(self.policy.database_path, run.run_id, rule)
        try:
            policy = self.policy.read()
        except PolicyCorruptError:
            policy = None
        site_allowed = rule is not None and rule in self.policy.site_rules()
        return GateState(policy, self.broker.store.is_running(run.run_id), site_allowed)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        """Whether ``check`` would ask because of the target's risk category.

        Reads the policy fresh under the run's mode. Full Auto with
        Inherit never asks, so its batches run whole. A Block or an
        unreadable policy is not an ask: ``check`` refuses that step.
        """
        # A shell line's union can ask on a non-primary kind (r4):
        # delete=Allow with send=Ask still asks. A desktop gesture with a
        # second control asks on either control's risk (task 610).
        if tool == "shell_run":
            risks = shell_categories(target)
        elif tool == "desktop_act":
            risks = desktop_risks(target)
        else:
            risk = risk_category(tool, target)
            risks = (risk,) if risk is not None else ()
        if not risks:
            return False
        categories, _ = applicable_categories(tool, target, run.taint.is_set())
        try:
            policy = self.policy.read()
        except PolicyCorruptError:
            return False
        results = {
            category: gate_result(
                category, policy.choice_for(category), run.approval_mode, run.taint.is_set()
            )
            for category in categories
        }
        return any(results.get(risk) == "ask" for risk in risks) and "block" not in results.values()

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        """The gate's answer, and one sink line for it.

        A check cancelled while it waits (a stop, the watchdog or shutdown
        ends the run; the broker expires the open card) still writes its
        line, from the answer the broker left behind: the owner's own
        answer when the card was already decided, ``expired`` when it was
        still open, and reason ``ended`` either way.
        """
        tainted = run.taint.is_set()
        try:
            outcome = await self._decide(run, tool, target)
        except asyncio.CancelledError:
            answer = self.broker.take_cancelled_answer(run.run_id)
            self._write_line(
                run,
                tool,
                target,
                tainted,
                GateOutcome(
                    GateDecision(False, _ENDED),
                    asked=answer is not None,
                    resolution=answer.resolution if answer is not None else None,
                    request_id=answer.request_id if answer is not None else None,
                    reason="ended",
                ),
            )
            raise
        if not outcome.decision.allowed and outcome.reason is not None:
            note_step_refusal(_STEP_REASONS[outcome.reason])
        self._write_line(run, tool, target, tainted, outcome)
        return outcome.decision

    async def precheck(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        """Refuse a Block, an ended run or a hard deny without opening a card.

        A tool that must read one target detail to build its card (a reply
        draft looks up the original's recipients) calls this first, so a
        Block still refuses before Mail runs. The normal ``check`` follows.
        """
        outcome = await self._decide(run, tool, target, ask=False)
        if not outcome.decision.allowed and outcome.reason is not None:
            note_step_refusal(_STEP_REASONS[outcome.reason])
            self._write_line(run, tool, target, run.taint.is_set(), outcome)
        return outcome.decision

    def _write_line(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        tainted: bool,
        outcome: GateOutcome,
    ) -> None:
        """The sink's gate line, from what this check decided."""
        allowed = outcome.decision.allowed
        write_line(
            GateDecisionLine(
                run.run_id,
                outcome.request_id,
                tool,
                "asked" if outcome.asked else ("allowed" if allowed else "refused"),
                line_category(tool, target, tainted),
                outcome.resolution,
                outcome.reason,
            )
        )

    async def _decide(
        self, run: RunContext, tool: str, target: ToolTarget, *, ask: bool = True
    ) -> GateOutcome:
        tainted = run.taint.is_set()
        categories: tuple[CategoryId, ...]
        primary: CategoryId | None
        categories, primary = applicable_categories(tool, target, tainted)
        mode = run.approval_mode
        # The per-site Web rule this step could match or be offered.
        rule = (
            None
            if always_asks(tool, target)
            else site_rule_for(tool, categories, target.url, local_network=target.local_network)
        )

        def refused(text: str, reason: RefusalReason, line: GateReason) -> GateOutcome:
            refusal = step_refusal(reason, run, tool, categories, primary, target)
            return GateOutcome(GateDecision(False, text, step_refusal=refusal), reason=line)

        if not self.tokens.is_live(run):
            return GateOutcome(GateDecision(False, _ENDED), reason="ended")
        if (denied := hard_deny_text(tool, target)) is not None:
            return refused(denied, "hard_denied", "hard_deny")
        forced = always_asks(tool, target) or asks_when_tainted(tool, tainted)
        if primary is None and forced:
            # A tainted-ask tool with no category of its own still asks
            # (task 319 round 2): it carries Memory for that check, like
            # the goal and schedule writes, so it can never skip the card.
            memory: CategoryId = "memory"
            categories, primary = (memory,), memory
        live, live_refusal = live_check(
            self.tokens,
            lambda run: self._snapshot(run, rule),
            run,
            tool,
            categories,
            primary,
            target,
            mode,
        )
        allowed = GateOutcome(GateDecision(True, live=live, live_refusal=live_refusal))
        if primary is None:
            return allowed
        # One snapshot, off the loop: the policy and the run state the
        # decision below rests on. ``live`` re-reads before each step,
        # so a Block landing after this snapshot still refuses there.
        state = await asyncio.to_thread(self._snapshot, run, rule)
        if state.policy is None:
            return refused(
                "The permission policy is unreadable, so this is blocked "
                f"({categories[0]}). Do not retry this or an equivalent action.",
                "policy_unreadable",
                "policy_unreadable",
            )
        results: dict[CategoryId, EffectiveResult] = {
            category: gate_result(category, state.policy.choice_for(category), mode, tainted)
            for category in categories
        }
        blocking: CategoryId | None = next((c for c in categories if results[c] == "block"), None)
        if blocking is not None:
            return refused(blocked_reason(blocking), "blocked_by_policy", "block")
        if "ask" in results.values() and refuses_instead_of_asking(tool):
            # No card, no step refusal: the caller (a card picture
            # fetch) simply goes without, and the tool call itself
            # still succeeds (task 626 review). The outcome carries no
            # reason, so ``check`` notes no step refusal for it.
            return GateOutcome(
                GateDecision(False, "Not fetched: this needs the owner's approval first.")
            )
        if not forced and ("ask" not in results.values() or never_asks(tool)):
            if not self.tokens.is_live(run) or not state.running:
                return GateOutcome(GateDecision(False, _ENDED), reason="ended")
            return allowed
        # A stored site rule answers the Web Ask; Block was checked above.
        if rule is not None and state.site_allowed:
            if not self.tokens.is_live(run) or not state.running:
                return GateOutcome(GateDecision(False, _ENDED), reason="ended")
            return allowed
        if not ask:
            return allowed
        return await self._ask(run, tool, target, categories, primary, live, live_refusal, rule)

    async def _ask(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        categories: tuple[CategoryId, ...],
        primary: CategoryId,
        live: Callable[[], bool],
        live_refusal: Callable[[], StepRefusal | None],
        rule: SiteRule | None,
    ) -> GateOutcome:
        started = perf_counter()
        started_at = utc_now_iso()
        card = build_card(run, tool, target, categories, primary, rule)
        try:
            answer = await self.broker.request(card.request)
        except asyncio.CancelledError:
            record_cancelled_approval_step(run, tool, target, started_at, started)
            raise
        if answer.resolution is None:
            # No card opened, so the owner was never asked: the line must
            # not say ``asked`` and the answer must not claim a decision.
            # There was no wait to record either, except a card that could
            # not open because the run ended: that records as stopped,
            # like the refusal it answers with.
            refusal = answer.refusal if answer.refusal is not None else "not_running"
            if refusal == "not_running":
                record_approval_step(run, tool, target, None, started_at, started)
            return await self._refused_without_card(
                run, tool, target, categories, primary, card.summary, refusal
            )
        return await self._answered(
            run, tool, target, categories, card, answer, started_at, started, live, live_refusal
        )

    async def _answered(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        categories: tuple[CategoryId, ...],
        card: ApprovalCard,
        answer: ApprovalAnswer,
        started_at: str,
        started: float,
        live: Callable[[], bool],
        live_refusal: Callable[[], StepRefusal | None],
    ) -> GateOutcome:
        """The decision once the owner answered the card."""
        status = answer.resolution
        summary = card.summary
        presentation = card.presentation

        def outcome(decision: GateDecision, reason: GateReason | None) -> GateOutcome:
            return GateOutcome(decision, True, status, answer.request_id, reason)

        try:
            record_approval_step(run, tool, target, status, started_at, started)
            # One fresh snapshot after the wait, off the loop. A Block that
            # landed while waiting (expiring this card) refuses as a Block,
            # not as an owner decision, and never dispatches.
            state = await asyncio.to_thread(self._snapshot, run)
        except asyncio.CancelledError:
            # Cancelled after the owner answered: leave the answer for
            # ``check`` so its line still says what was decided.
            self.broker.note_cancelled_answer(run.run_id, answer)
            raise
        blocking = blocking_category(state, categories, run.approval_mode)
        if blocking is not None:
            refusal = StepRefusal(
                "blocked_by_policy" if state.policy is not None else "policy_unreadable",
                categories,
                presentation.title_key,
                presentation.title_args,
            )
            return outcome(
                GateDecision(False, blocked_reason(blocking), step_refusal=refusal), "block"
            )
        if status != "allowed":
            return outcome(
                GateDecision(
                    False,
                    f"The owner did not approve this: {summary}. "
                    "Do not retry this or an equivalent action.",
                ),
                "owner" if status == "denied" else "expired",
            )
        if not self.tokens.is_live(run) or not state.running:
            return outcome(GateDecision(False, _ENDED), "ended")
        return outcome(GateDecision(True, live=live, live_refusal=live_refusal), None)

    async def _refused_without_card(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        categories: tuple[CategoryId, ...],
        primary: CategoryId,
        summary: str,
        refusal: ApprovalOpenRefusal,
    ) -> GateOutcome:
        """The truthful refusal when no card opened (task 424)."""
        match refusal:
            case "blocked":
                # A Block landed between the policy read and the card
                # opening; the store left no pending card to allow.
                # One fresh snapshot, off the loop (task 397).
                state = await asyncio.to_thread(self._snapshot, run)
                blocking = blocking_category(state, categories, run.approval_mode)
                reason: RefusalReason = (
                    "blocked_by_policy" if state.policy is not None else "policy_unreadable"
                )
                return GateOutcome(
                    GateDecision(
                        False,
                        blocked_reason(blocking or primary),
                        step_refusal=step_refusal(reason, run, tool, categories, primary, target),
                    ),
                    reason="block",
                )
            case "not_running":
                return GateOutcome(GateDecision(False, _ENDED), reason="ended")
            case "already_pending":
                text = (
                    "Another approval card for this run is already waiting for "
                    "the owner, so this action was not shown to them and was "
                    f"not taken: {summary}. Do not retry it until that card "
                    "is decided."
                )
                return GateOutcome(GateDecision(False, text), reason="already_asking")
            case "earlier_denied":
                text = (
                    "The owner denied an earlier approval in this run, so no "
                    f"new card was shown for this action: {summary}. "
                    "Do not retry this or an equivalent action."
                )
                return GateOutcome(GateDecision(False, text), reason="owner")
            case "earlier_expired":
                text = (
                    "An earlier approval in this run expired unanswered, so "
                    f"no new card was shown for this action: {summary}. "
                    "Do not retry this or an equivalent action."
                )
                return GateOutcome(GateDecision(False, text), reason="expired")
