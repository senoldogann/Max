"""Approvals, decided by the permission policy in every approval mode.

The gate reads the policy fresh on every check (docs/permissions.md):
the applicable categories are the tool's own category plus the resolved
risk category, and Block beats Ask, which beats Allow, across them. An
explicit Ask or Block applies in Full Auto too. A run in progress takes
the stricter of its start rule (bound with its mode when it was
claimed, task 386) and the current rule -- the current policy under
the run's current mode (for a scheduled run, the stricter of the
schedule's mode and its conversation's) -- so a mid-run loosening
never widens it and a narrowing applies at once. A run without a start
rule refuses categorized tools; there is no fallback. A SOUL.md write
always asks unless blocked, and so does a memory, goal or schedule
write in a tainted conversation, which then carries the Memory
category for that check (task 319). An unreadable policy fails closed
for categorized tools, and ``live`` re-evaluates the whole decision
before each step of a multi-step act, refusing with a typed reason.
"""

import logging

from maxd.agent.gate.classifier import RiskCategory, classify
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.taint import asks_when_tainted
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.targets import classifier_target
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.presentation import approval_presentation, presentation_json
from maxd.approvals.summary import approval_summary, target_details
from maxd.approvals.types import ApprovalRequest, GateRefusal, LiveCheck
from maxd.desktop.protected import PROTECTED_APP_BUNDLE_IDS, PROTECTED_INPUT_DENIED
from maxd.desktop.service import MAX_BUNDLE_IDS, SELF_CONTROL_DENIED
from maxd.store.policy import (
    CATEGORIES,
    CategoryId,
    EffectiveResult,
    PolicyCorruptError,
    PolicyStore,
    gate_result,
    stricter,
)

_RISK: dict[RiskCategory, CategoryId] = {
    RiskCategory.PAYMENT: "payment",
    RiskCategory.SEND: "send",
    RiskCategory.DELETE: "delete",
    RiskCategory.SYSTEM_SETTINGS: "system_settings",
}

_ENDED = "This run has ended. The action was not taken."
_CHANGED = (
    "Permissions changed while this was running. Steps already done stay done; "
    "nothing further was done. To go on, call the tool again with only the steps "
    "not yet taken; that call will ask the owner."
)

_RANK: dict[EffectiveResult, int] = {"allow": 0, "ask": 1, "block": 2}

logger = logging.getLogger(__name__)


#: Goal and schedule writes have no category of their own; while the
#: conversation is tainted they take Memory for that check, because a
#: goal or a schedule is something Max keeps beyond this chat and the
#: danger is outside text saving itself (lead decision, task 319).
_TAINTED_MEMORY_TOOLS = frozenset({"goal_create", "goal_update_progress", "schedule_create"})


def _tool_category(tool: str, tainted: bool) -> CategoryId | None:
    """The tool's own category; goal and schedule tools have none of
    their own (risk only), except a tainted write, which is Memory.

    ``web_fetch`` reads a page over plain HTTP, so it is web browsing like the
    browser tools: a Block refuses it and an Ask asks (task 325 review).
    """
    if tool.startswith("browser_") or tool == "web_fetch":
        return "web_browsing"
    if tool.startswith("desktop_"):
        return "desktop_control"
    if tool.startswith("memory_"):
        return "memory"
    if tainted and tool in _TAINTED_MEMORY_TOOLS:
        return "memory"
    return None


def _applicable(
    tool: str, target: ToolTarget, tainted: bool
) -> tuple[tuple[CategoryId, ...], CategoryId | None]:
    """Applicable categories in catalog order, and the most specific one.

    The most specific is the resolved risk category when there is one,
    else the tool category; it drives the card's summary and the single
    ``category`` older readers see.
    """
    own = _tool_category(tool, tainted)
    if tool == "memory_write" and target.name == "soul":
        # A SOUL.md write changes standing behavior: system settings on top
        # of memory, so a Block on either refuses it.
        risk: CategoryId | None = "system_settings"
    else:
        risk = _RISK.get(classify(classifier_target(tool, target)).category)
    found = {category for category in (own, risk) if category is not None}
    return tuple(category for category in CATEGORIES if category in found), risk or own


def _never_asks(tool: str) -> bool:
    """``memory_recall`` reads the owner's own past chats: a Memory
    Block refuses it, but an Ask never turns the read into a card."""
    return tool == "memory_recall"


def _always_asks(tool: str, target: ToolTarget) -> bool:
    """A SOUL.md write asks in every mode, Full Auto included (owner
    decision 2026-12-11). A Block still refuses it; an Allow or the mode
    cannot relax it below Ask."""
    return tool == "memory_write" and target.name == "soul"


def _blocked_reason(category: CategoryId) -> str:
    return f"Blocked by permissions: {category}. Do not retry this or an equivalent action."


def _no_start_rule_reason(category: CategoryId) -> str:
    return (
        "This run started without a permission start rule, so this is "
        f"blocked ({category}). Do not retry this or an equivalent action."
    )


class ApprovalGate:
    def __init__(self, broker: ApprovalBroker, tokens: RunTokens, policy: PolicyStore) -> None:
        self.broker = broker
        self.tokens = tokens
        self.policy = policy

    def _results(
        self, run: RunContext, categories: tuple[CategoryId, ...], tainted: bool
    ) -> dict[CategoryId, EffectiveResult]:
        """Each category's result: the stricter of the run's start rule
        and the current rule. The current rule reads the policy fresh
        under the conversation's or schedule's current mode, so a mode
        narrowed mid-run applies at once and a mode loosened mid-run
        cannot broaden past the start rule. Taint that set mid-run
        raises the start side too. Raises ``PolicyCorruptError``."""
        policy, current_mode = self.policy.read_with_current_mode(run.run_id, run.schedule_id)
        if current_mode is None:
            # The run or its conversation is gone; the run keeps its
            # start mode, and the log says so (task 386).
            logger.warning("current_mode_missing", extra={"run_id": run.run_id})
        mode = current_mode or run.approval_mode
        start = dict(run.start_rule) if run.start_rule is not None else {}
        results: dict[CategoryId, EffectiveResult] = {}
        for category in categories:
            current = gate_result(category, policy.choice_for(category), mode, tainted)
            # No start rule (or a category missing from it) blocks: no fallback.
            began: EffectiveResult = start.get(category, "block")
            if tainted and category == "run_commands" and began == "allow":
                began = "ask"
            results[category] = stricter(began, current)
        return results

    def _live(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        baseline: dict[CategoryId, EffectiveResult],
    ) -> LiveCheck:
        """The dispatch-time re-check for one allowed decision.

        Every allowed decision carries it, so each step of a multi-step
        act re-checks after a Stop and after a permission change, not
        only approved risky steps. It re-evaluates the whole decision
        against the baseline the decision was made under: a result
        stricter than the baseline refuses -- Block with its category,
        Ask as permissions changed (no card in the middle of a batch;
        the next call opens it). An approved card's baseline is Ask, so
        the approval itself never trips it. A forced ask that set after
        the decision -- taint landing mid-run -- is an Ask the baseline
        never carried, so it refuses the same way. Only a run that
        really ended says so."""

        def live() -> GateRefusal | None:
            if not self.tokens.is_live(run) or not self.broker.store.is_running(run.run_id):
                return GateRefusal("ended", _ENDED)
            tainted = run.taint.is_set()
            categories, primary = _applicable(tool, target, tainted)
            forced = _always_asks(tool, target) or asks_when_tainted(tool, tainted)
            if primary is None and forced:
                memory: CategoryId = "memory"
                categories = (memory,)
                primary = memory
            if not categories or primary is None:
                return None
            if run.start_rule is None:
                return GateRefusal("blocked", _no_start_rule_reason(categories[0]), categories[0])
            try:
                results = self._results(run, categories, tainted)
            except PolicyCorruptError:
                return GateRefusal(
                    "policy_unreadable",
                    "The permission policy is unreadable, so this is blocked "
                    f"({categories[0]}). Do not retry this or an equivalent action.",
                    categories[0],
                )
            for category in categories:
                if _RANK[results[category]] <= _RANK[baseline.get(category, "allow")]:
                    continue
                if results[category] == "block":
                    return GateRefusal("blocked", _blocked_reason(category), category)
                return GateRefusal("permissions_changed", _CHANGED, category)
            if forced and _RANK[baseline.get(primary, "allow")] < _RANK["ask"]:
                # The decision was allowed without a card; a forced ask
                # (taint set mid-run) now stands over it. The next call
                # opens the card.
                return GateRefusal("permissions_changed", _CHANGED, primary)
            return None

        return live

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        """Whether ``check`` would ask because of the target's risk category.

        Under the stricter of the start rule and the current rule, so a
        batch splits whenever the next call would open a card. A Block
        or an unreadable policy is not an ask: ``check`` refuses."""
        risk = _RISK.get(classify(classifier_target(tool, target)).category)
        if risk is None:
            return False
        categories, _ = _applicable(tool, target, run.taint.is_set())
        try:
            results = self._results(run, categories, run.taint.is_set())
        except PolicyCorruptError:
            return False
        return results.get(risk) == "ask" and "block" not in results.values()

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        tainted = run.taint.is_set()
        categories: tuple[CategoryId, ...]
        primary: CategoryId | None
        categories, primary = _applicable(tool, target, tainted)
        if not self.tokens.is_live(run):
            return GateDecision(False, _ENDED)
        if tool == "desktop_act" and target.app_bundle_id in MAX_BUNDLE_IDS:
            # Hard deny: no policy choice or approval overrides it.
            return GateDecision(False, SELF_CONTROL_DENIED)
        if tool == "desktop_act" and target.app_bundle_id in PROTECTED_APP_BUNDLE_IDS:
            # Hard deny: native input into a protected app, always (task 226).
            return GateDecision(False, PROTECTED_INPUT_DENIED)
        forced = _always_asks(tool, target) or asks_when_tainted(tool, tainted)
        if primary is None and not forced:
            return GateDecision(True, live=self._live(run, tool, target, {}))
        if primary is None:
            # A tainted-ask tool with no category of its own still asks
            # (task 319 round 2): it carries Memory for that check, like
            # the goal and schedule writes, so it can never skip the card.
            memory: CategoryId = "memory"
            categories, primary = (memory,), memory
        if run.start_rule is None:
            return GateDecision(False, _no_start_rule_reason(categories[0]))
        try:
            results = self._results(run, categories, tainted)
        except PolicyCorruptError:
            return GateDecision(
                False,
                "The permission policy is unreadable, so this is blocked "
                f"({categories[0]}). Do not retry this or an equivalent action.",
            )
        blocking: CategoryId | None = next((c for c in categories if results[c] == "block"), None)
        if blocking is not None:
            return GateDecision(False, _blocked_reason(blocking))
        if not forced and ("ask" not in results.values() or _never_asks(tool)):
            live = self._live(run, tool, target, results)
            if refused := live():
                return GateDecision(False, refused.reason)
            return GateDecision(True, live=live)
        # The card approves an Ask, so the baseline carries Ask for the
        # primary category even when a forced ask sits over an Allow.
        baseline = dict(results)
        baseline[primary] = stricter(baseline[primary], "ask")
        return await self._ask(run, tool, target, categories, primary, baseline)

    async def _ask(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        categories: tuple[CategoryId, ...],
        primary: CategoryId,
        baseline: dict[CategoryId, EffectiveResult],
    ) -> GateDecision:
        details = target_details(target)
        summary = approval_summary(primary, details)
        presentation = approval_presentation(tool, primary, target)
        details["presentation"] = presentation_json(presentation)
        status = await self.broker.request(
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
        live = self._live(run, tool, target, baseline)
        # A Block that landed while waiting (expiring this card) refuses
        # as a Block, not as an owner decision, and never dispatches.
        refused = live()
        if refused is not None and refused.kind in ("blocked", "policy_unreadable"):
            return GateDecision(False, refused.reason)
        if status != "allowed":
            return GateDecision(
                False,
                f"The owner did not approve this: {summary}. "
                "Do not retry this or an equivalent action.",
            )
        if refused is not None:
            return GateDecision(False, refused.reason)
        return GateDecision(True, live=live)
