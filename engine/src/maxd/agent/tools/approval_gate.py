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
from maxd.agent.tools.desktop_card import desktop_card_target
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_categories import (
    always_asks,
    applicable_categories,
    blocked_reason,
    blocking_category,
    line_category,
    never_asks,
    risk_category,
    shell_categories,
)
from maxd.agent.tools.gate_outcome import GateOutcome, hard_deny_text
from maxd.agent.tools.gate_refusals import (
    RunLiveness,
    live_check,
    redacted_details,
    step_refusal,
)
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.fill_card import redacted_presentation
from maxd.approvals.presentation import approval_presentation, presentation_json
from maxd.approvals.summary import approval_summary, target_details
from maxd.approvals.types import ApprovalOpenRefusal, ApprovalRequest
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
    "unshowable": "unshowable",
}

_ENDED = "This run has ended. The action was not taken."


def _action_categories(
    tool: str, target: ToolTarget, tainted: bool
) -> tuple[tuple[CategoryId, ...], CategoryId | None, bool]:
    categories, primary = applicable_categories(tool, target, tainted)
    forced = always_asks(tool, target) or asks_when_tainted(tool, tainted)
    if primary is None and forced:
        # A forced-Ask tool with no category still reaches the card under Memory.
        return ("memory",), "memory", forced
    return categories, primary, forced


class ApprovalGate:
    def __init__(self, broker: ApprovalBroker, tokens: RunLiveness, policy: PolicyStore) -> None:
        self.broker = broker
        self.tokens = tokens
        self.policy = policy

    def _snapshot(self, run: RunContext) -> GateState:
        """The policy and the run state, fresh, in one read.

        Both stores sit on the one engine database, so the read is one
        statement on one connection. A gate built over two databases
        (no production wiring does) keeps the separate reads rather
        than reading the run state from the policy's database.
        Synchronous: async callers run it in a thread.
        """
        if self.policy.database_path == self.broker.store.database_path:
            return read_gate_state(self.policy.database_path, run.run_id)
        try:
            policy = self.policy.read()
        except PolicyCorruptError:
            policy = None
        return GateState(policy, self.broker.store.is_running(run.run_id))

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        """Whether ``check`` would ask because of the target's risk category.

        Reads the policy fresh under the run's mode. Full Auto with
        Inherit never asks, so its batches run whole. A Block or an
        unreadable policy is not an ask: ``check`` refuses that step.
        """
        # A shell line's union can ask on a non-primary kind (r4):
        # delete=Allow with send=Ask still asks.
        risks = shell_categories(target) if tool == "shell_run" else ()
        if tool != "shell_run":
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

    async def _decide(self, run: RunContext, tool: str, target: ToolTarget) -> GateOutcome:
        tainted = run.taint.is_set()
        categories, primary, forced = _action_categories(tool, target, tainted)
        mode = run.approval_mode

        def refused(text: str, reason: RefusalReason, line: GateReason) -> GateOutcome:
            refusal = step_refusal(reason, run, tool, categories, primary, target)
            return GateOutcome(GateDecision(False, text, step_refusal=refusal), reason=line)

        if not self.tokens.is_live(run):
            return GateOutcome(GateDecision(False, _ENDED), reason="ended")
        if (denied := hard_deny_text(tool, target)) is not None:
            return refused(denied, "hard_denied", "hard_deny")
        live, live_refusal = live_check(
            self.tokens,
            self._snapshot,
            run,
            tool,
            categories,
            primary,
            target,
            mode,
            tainted_at_check=tainted,
        )
        allowed = GateOutcome(GateDecision(True, live=live, live_refusal=live_refusal))
        if primary is None:
            return allowed
        # One snapshot, off the loop: the policy and the run state the
        # decision below rests on. ``live`` re-reads before each step,
        # so a Block landing after this snapshot still refuses there.
        state = await asyncio.to_thread(self._snapshot, run)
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
        if not forced and ("ask" not in results.values() or never_asks(tool)):
            if not self.tokens.is_live(run) or not state.running:
                return GateOutcome(GateDecision(False, _ENDED), reason="ended")
            return allowed
        shown = desktop_card_target(run, tool, target, tainted)
        if shown is None:
            return refused(
                "The full action does not fit the approval card. Ask the owner to do it by hand.",
                "unshowable",
                "unshowable",
            )
        return await self._ask(run, tool, shown, categories, primary, live, live_refusal)

    async def _ask(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        categories: tuple[CategoryId, ...],
        primary: CategoryId,
        live: Callable[[], bool],
        live_refusal: Callable[[], StepRefusal | None],
    ) -> GateOutcome:
        started = perf_counter()
        started_at = utc_now_iso()
        # The summary and details are owner-facing, and the target can carry a
        # filled secret (a page echo, a field name): redact them — and the card
        # built from the same target — before they reach a card or the trail.
        details = redacted_details(run, target_details(target))
        summary = run.activity.redact(approval_summary(primary, details))
        presentation = redacted_presentation(
            approval_presentation(tool, primary, target), run.activity.redact
        )
        details["presentation"] = presentation_json(presentation)
        try:
            answer = await self.broker.request(
                ApprovalRequest(
                    run.run_id,
                    tool,
                    primary,
                    summary,
                    details,
                    categories=categories,
                    title_key=presentation.title_key,
                    title_args=presentation.title_args,
                    icon=presentation.icon,
                    details=presentation.details,
                )
            )
        except asyncio.CancelledError:
            record_cancelled_approval_step(run, tool, target, started_at, started)
            raise
        status = answer.resolution
        if status is None:
            # No card opened, so the owner was never asked: the line must
            # not say ``asked`` and the answer must not claim a decision.
            # There was no wait to record either, except a card that could
            # not open because the run ended: that records as stopped,
            # like the refusal it answers with.
            refusal = answer.refusal if answer.refusal is not None else "not_running"
            if refusal == "not_running":
                record_approval_step(run, tool, target, None, started_at, started)
            return await self._refused_without_card(
                run, tool, target, categories, primary, summary, refusal
            )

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
