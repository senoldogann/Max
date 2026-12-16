"""Approvals, decided by the permission policy in every approval mode.

The gate reads the policy fresh on every check (docs/permissions.md): the applicable categories are
the tool's own category plus the resolved risk category, and Block beats Ask, which beats Allow,
across them. An explicit Ask or Block applies in Full Auto too; Inherit keeps the run's saved mode
deciding. An IDENTITY.md or SOUL.md write, giving a page a file the run did not download, and a
run download going to another site (task 398) always ask unless blocked, and so does a memory,
goal or schedule write in a tainted conversation, which then carries the Memory category for that
check (task 319). A ``web_fetch`` in a tainted conversation asks as a send beside web browsing
(task 358). An unreadable policy fails closed for categorized tools, and ``live`` re-reads the
policy so a mid-run Block refuses the next step of a multi-step act. Each check and each ``live``
reads the policy and the run state in one statement on one connection, off the event loop, so a
locked database never blocks the loop (task 397).
"""

import asyncio
from collections.abc import Callable
from functools import partial
from time import perf_counter

from maxd.agent.run_context import RunContext
from maxd.agent.taint import effective_taint
from maxd.agent.tools.desktop_card import UNSHOWABLE_TEXT, desktop_card_target
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_card import ApprovalCard, build_card
from maxd.agent.tools.gate_card_binding import card_binding, card_run_outcome
from maxd.agent.tools.gate_categories import (
    action_categories,
    always_asks,
    blocked_reason,
    blocking_category,
    never_asks,
    refuses_instead_of_asking,
)
from maxd.agent.tools.gate_clipboard import clipboard_write_live
from maxd.agent.tools.gate_never_ask import (
    TURNED_OFF_TEXT,
    mode_live,
    never_ask_floor,
    never_ask_outcome,
)
from maxd.agent.tools.gate_outcome import (
    ENDED_TEXT,
    STEP_REASONS,
    GateOutcome,
    cancelled_outcome,
    hard_deny_text,
    write_gate_line,
)
from maxd.agent.tools.gate_refusals import LivePair, RunLiveness, live_check, step_refusal
from maxd.agent.tools.gate_risk import asks_for_risk
from maxd.agent.tools.gate_unopened import refused_without_card
from maxd.approvals.broker import ApprovalAnswer, ApprovalBroker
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
from maxd.tool_steps import note_step_refusal, utc_now_iso


class ApprovalGate:
    def __init__(self, broker: ApprovalBroker, tokens: RunLiveness, policy: PolicyStore) -> None:
        self.broker = broker
        self.tokens = tokens
        self.policy = policy

    def _live_for(self, rule: SiteRule | None) -> Callable[..., LivePair]:
        """``live_check`` bound to this gate's snapshot for the step's site rule."""
        return partial(live_check, self.tokens, lambda run: self._snapshot(run, rule))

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
        """Whether ``check`` would ask because of the target's risk category."""
        return asks_for_risk(lambda: self._snapshot(run).policy, run, tool, target)

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        """The gate's answer, and one sink line for it.

        A check cancelled while it waits (a stop, the watchdog or shutdown
        ends the run; the broker expires the open card) still writes its
        line, from the answer the broker left behind: the owner's own
        answer when the card was already decided, ``expired`` when it was
        still open, and reason ``ended`` either way.
        """
        tainted = effective_taint(run, tool)
        try:
            outcome = await self._decide(run, tool, target)
        except asyncio.CancelledError:
            answer = self.broker.take_cancelled_answer(run.run_id)
            write_gate_line(run, tool, target, tainted, cancelled_outcome(answer))
            raise
        if not outcome.decision.allowed and outcome.reason is not None:
            note_step_refusal(STEP_REASONS[outcome.reason])
        write_gate_line(run, tool, target, tainted, outcome)
        return outcome.decision

    async def precheck(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        """Refuse a Block, an ended run or a hard deny without opening a card.

        A tool that must read one target detail to build its card (a reply
        draft looks up the original's recipients) calls this first, so a
        Block still refuses before Mail runs. The normal ``check`` follows.
        """
        outcome = await self._decide(run, tool, target, ask=False)
        if not outcome.decision.allowed and outcome.reason is not None:
            note_step_refusal(STEP_REASONS[outcome.reason])
            write_gate_line(run, tool, target, effective_taint(run, tool), outcome)
        return outcome.decision

    async def _decide(
        self, run: RunContext, tool: str, target: ToolTarget, *, ask: bool = True
    ) -> GateOutcome:
        tainted = effective_taint(run, tool)
        categories, primary, forced = action_categories(tool, target, tainted)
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
            return GateOutcome(GateDecision(False, ENDED_TEXT), reason="ended")
        if (denied := hard_deny_text(tool, target)) is not None:
            return refused(denied, "hard_denied", "hard_deny")
        live, live_refusal = self._live_for(rule)(
            run, tool, categories, primary, target, None, tainted_at_check=tainted
        )
        if tool == "desktop_clipboard_write":
            live = clipboard_write_live(live, run.taint.is_set, tainted)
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
        # The floor keeps its card under the mode (review of #1020).
        floor = never_ask_floor(tool, target, tainted, categories)
        never_ask = state.policy.never_ask and not floor
        results: dict[CategoryId, EffectiveResult] = {
            category: gate_result(
                category, state.policy.choice_for(category), mode, tainted, never_ask
            )
            for category in categories
        }
        blocking: CategoryId | None = next((c for c in categories if results[c] == "block"), None)
        if blocking is not None:
            return refused(blocked_reason(blocking), "blocked_by_policy", "block")
        # Task 311: an earlier card answer in this run, never past the Block check.
        card_outcome = card_run_outcome(
            run, card_binding(tool, target), self.tokens.is_live(run) and state.running, allowed
        )
        if card_outcome is not None:
            return card_outcome
        if never_ask:
            return await never_ask_outcome(
                self.broker,
                self.tokens,
                state,
                self._live_for(rule),
                run,
                tool,
                target,
                categories,
                primary,
                tainted,
                floor,
            )
        if "ask" in results.values() and refuses_instead_of_asking(tool):
            # No card, no step refusal: a card picture fetch goes without and
            # the tool call still succeeds (task 626 review); no reason is set.
            return GateOutcome(
                GateDecision(False, "Not fetched: this needs the owner's approval first.")
            )
        # Offered only on a sole Mac-control Ask from policy/mode (task 392).
        offered = not forced and categories == ("desktop_control",) and results[primary] == "ask"
        granted = offered and self.broker.has_run_grant(run.run_id, state.policy.revision)
        if granted or (not forced and ("ask" not in results.values() or never_asks(tool))):
            if not self.tokens.is_live(run) or not state.running:
                return GateOutcome(GateDecision(False, ENDED_TEXT), reason="ended")
            if granted:
                live, live_refusal = self._live_for(rule)(
                    run,
                    tool,
                    categories,
                    primary,
                    target,
                    state.policy.revision,
                    tainted_at_check=tainted,
                )
            return GateOutcome(GateDecision(True, live=live, live_refusal=live_refusal))
        # A stored site rule answers the Web Ask; Block was checked above.
        if rule is not None and state.site_allowed:
            if not self.tokens.is_live(run) or not state.running:
                return GateOutcome(GateDecision(False, ENDED_TEXT), reason="ended")
            return allowed
        if not ask:
            return allowed
        shown = desktop_card_target(run, tool, target, tainted)
        if shown is None:
            return refused(UNSHOWABLE_TEXT, "unshowable", "unshowable")
        card = build_card(
            run,
            tool,
            shown,
            categories,
            primary,
            rule,
            offered,
            state.policy.revision,
            forced=floor,
        )
        return await self._ask(
            run, tool, shown, categories, primary, card, live, live_refusal, rule, tainted
        )

    async def _ask(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        categories: tuple[CategoryId, ...],
        primary: CategoryId,
        card: ApprovalCard,
        live: Callable[[], bool],
        live_refusal: Callable[[], StepRefusal | None],
        rule: SiteRule | None,
        tainted: bool,
    ) -> GateOutcome:
        started = perf_counter()
        started_at = utc_now_iso()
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
            return await refused_without_card(
                self._snapshot, run, tool, target, categories, primary, card.summary, refusal
            )
        return await self._answered(
            run,
            tool,
            target,
            categories,
            card,
            answer,
            started_at,
            started,
            live,
            live_refusal,
            rule,
            tainted,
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
        rule: SiteRule | None,
        tainted: bool,
    ) -> GateOutcome:
        """The decision once the owner answered the card."""
        status = answer.resolution
        summary = card.summary
        presentation = card.presentation

        def outcome(decision: GateDecision, reason: GateReason | None) -> GateOutcome:
            return GateOutcome(
                decision, True, status, answer.request_id, reason, never_ask=answer.never_ask
            )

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
        binding = card_binding(tool, target)
        if status != "allowed":
            if binding is not None:
                run.activity.deny_card_fills()
            return outcome(
                GateDecision(
                    False,
                    f"The owner did not approve this: {summary}. "
                    "Do not retry this or an equivalent action.",
                ),
                "owner" if status == "denied" else "expired",
            )
        if not self.tokens.is_live(run) or not state.running:
            return outcome(GateDecision(False, ENDED_TEXT), "ended")
        if binding is not None:
            run.activity.approve_card(*binding)
        if answer.never_ask:
            # Mode-resolved card: toggle-off before dispatch refuses;
            # live carries the basis for later steps (task 830).
            if state.policy is None or not state.policy.never_ask:
                return outcome(GateDecision(False, TURNED_OFF_TEXT), None)
            live, live_refusal = mode_live(
                self._live_for(rule), run, tool, categories, categories[0], target, tainted, True
            )
        # Bound to the offered revision; a change grants nothing (task 392).
        if (
            answer.scope == "run"
            and categories == ("desktop_control",)
            and state.policy is not None
            and state.policy.revision == card.revision
        ):
            self.broker.grant_run(run.run_id, card.revision)
            # Mac control carries no site rule, so the snapshot needs none. The
            # card was offered only on an unforced Ask, so the check was clean:
            # a taint landing later refuses the next step of the batch.
            live, live_refusal = self._live_for(None)(
                run,
                tool,
                categories,
                categories[0],
                target,
                card.revision,
                tainted_at_check=False,
            )
        return outcome(GateDecision(True, live=live, live_refusal=live_refusal), None)
