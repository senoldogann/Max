"""Approvals, decided by the permission policy in every approval mode.

The gate reads the policy fresh on every check (docs/permissions.md):
the applicable categories are the tool's own category plus the resolved
risk category, and Block beats Ask, which beats Allow, across them. An
explicit Ask or Block applies in Full Auto too; Inherit keeps the run's
saved mode deciding. A SOUL.md write always asks unless blocked, and so
does a memory, goal or schedule write in a tainted conversation, which
then carries the Memory category for that check (task 319). An
unreadable policy fails closed for categorized tools, and ``live``
re-reads the policy so a mid-run Block refuses the next step of a
multi-step act.
"""

from collections.abc import Callable

from maxd.agent.gate.classifier import RiskCategory, classify
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.taint import asks_when_tainted
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.targets import classifier_target
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.presentation import approval_presentation, presentation_json
from maxd.approvals.summary import approval_summary, target_details
from maxd.approvals.types import ApprovalRequest
from maxd.desktop.protected import PROTECTED_APP_BUNDLE_IDS, PROTECTED_INPUT_DENIED
from maxd.desktop.service import MAX_BUNDLE_IDS, SELF_CONTROL_DENIED
from maxd.files.categories import file_category, is_file_tool
from maxd.schedules.models import ApprovalMode
from maxd.store.policy import (
    CATEGORIES,
    CategoryId,
    EffectiveResult,
    PolicyCorruptError,
    PolicyStore,
    effective_result,
    gate_result,
)

_RISK: dict[RiskCategory, CategoryId] = {
    RiskCategory.PAYMENT: "payment",
    RiskCategory.SEND: "send",
    RiskCategory.DELETE: "delete",
    RiskCategory.SYSTEM_SETTINGS: "system_settings",
}

_ENDED = "This run has ended. The action was not taken."


#: Goal and schedule writes have no category of their own; while the
#: conversation is tainted they take Memory for that check, because a
#: goal or a schedule is something Max keeps beyond this chat and the
#: danger is outside text saving itself (lead decision, task 319).
_TAINTED_MEMORY_TOOLS = frozenset({"goal_create", "goal_update_progress", "schedule_create"})


def _tool_category(tool: str, target: ToolTarget, tainted: bool) -> CategoryId | None:
    """The tool's own category; goal and schedule tools have none of
    their own (risk only), except a tainted write, which is Memory.

    ``web_fetch`` reads a page over plain HTTP, so it is web browsing like the
    browser tools: a Block refuses it and an Ask asks (task 325 review). A
    file tool's category comes from the action its path's class set
    (``maxd.files.categories``, task 322).
    """
    if is_file_tool(tool):
        return file_category(target.action)
    if tool.startswith("browser_") or tool == "web_fetch":
        return "web_browsing"
    if tool.startswith("desktop_"):
        return "desktop_control"
    if tool.startswith("memory_"):
        return "memory"
    if tainted and tool in _TAINTED_MEMORY_TOOLS:
        return "memory"
    return None


def _risk(tool: str, target: ToolTarget) -> CategoryId | None:
    """The resolved risk category. A file tool has none: its path's words
    ("delete-me.txt") say nothing about the act, and its category is its own."""
    if is_file_tool(tool):
        return None
    return _RISK.get(classify(classifier_target(tool, target)).category)


def _applicable(
    tool: str, target: ToolTarget, tainted: bool
) -> tuple[tuple[CategoryId, ...], CategoryId | None]:
    """Applicable categories in catalog order, and the most specific one.

    The most specific is the resolved risk category when there is one,
    else the tool category; it drives the card's summary and the single
    ``category`` older readers see.
    """
    own = _tool_category(tool, target, tainted)
    if tool == "memory_write" and target.name == "soul":
        # A SOUL.md write changes standing behavior: system settings on top
        # of memory, so a Block on either refuses it.
        risk: CategoryId | None = "system_settings"
    else:
        risk = _risk(tool, target)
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


class ApprovalGate:
    def __init__(self, broker: ApprovalBroker, tokens: RunTokens, policy: PolicyStore) -> None:
        self.broker = broker
        self.tokens = tokens
        self.policy = policy

    def _blocking(
        self, categories: tuple[CategoryId, ...], mode: ApprovalMode
    ) -> CategoryId | None:
        """The first applicable Block in catalog order, reading fresh.

        An unreadable policy blocks categorized tools, reported against
        their first applicable category.
        """
        if not categories:
            return None
        try:
            policy = self.policy.read()
        except PolicyCorruptError:
            return categories[0]
        for category in categories:
            if effective_result(category, policy.choice_for(category), mode) == "block":
                return category
        return None

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        """Whether ``check`` would ask because of the target's risk category.

        Reads the policy fresh under the run's mode. Full Auto with
        Inherit never asks, so its batches run whole. A Block or an
        unreadable policy is not an ask: ``check`` refuses that step.
        """
        risk = _risk(tool, target)
        if risk is None:
            return False
        categories, _ = _applicable(tool, target, run.taint.is_set())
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
        return results.get(risk) == "ask" and "block" not in results.values()

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        tainted = run.taint.is_set()
        categories: tuple[CategoryId, ...]
        primary: CategoryId | None
        categories, primary = _applicable(tool, target, tainted)
        mode = run.approval_mode

        def live() -> bool:
            # Every allowed decision carries ``live`` so each step of a
            # multi-step act re-checks after a Stop and after a policy
            # change to Block, not only approved risky steps.
            if not self.tokens.is_live(run) or not self.broker.store.is_running(run.run_id):
                return False
            return self._blocking(categories, mode) is None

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
            return GateDecision(True, live=live)
        if primary is None:
            # A tainted-ask tool with no category of its own still asks
            # (task 319 round 2): it carries Memory for that check, like
            # the goal and schedule writes, so it can never skip the card.
            memory: CategoryId = "memory"
            categories, primary = (memory,), memory
        try:
            policy = self.policy.read()
        except PolicyCorruptError:
            return GateDecision(
                False,
                "The permission policy is unreadable, so this is blocked "
                f"({categories[0]}). Do not retry this or an equivalent action.",
            )
        results: dict[CategoryId, EffectiveResult] = {
            category: gate_result(category, policy.choice_for(category), mode, tainted)
            for category in categories
        }
        blocking: CategoryId | None = next((c for c in categories if results[c] == "block"), None)
        if blocking is not None:
            return GateDecision(False, _blocked_reason(blocking))
        if not forced and ("ask" not in results.values() or _never_asks(tool)):
            if not live():
                return GateDecision(False, _ENDED)
            return GateDecision(True, live=live)
        return await self._ask(run, tool, target, categories, primary, live)

    async def _ask(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        categories: tuple[CategoryId, ...],
        primary: CategoryId,
        live: Callable[[], bool],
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
        # A Block that landed while waiting (expiring this card) refuses
        # as a Block, not as an owner decision, and never dispatches.
        blocking = self._blocking(categories, run.approval_mode)
        if blocking is not None:
            return GateDecision(False, _blocked_reason(blocking))
        if status != "allowed":
            return GateDecision(
                False,
                f"The owner did not approve this: {summary}. "
                "Do not retry this or an equivalent action.",
            )
        if not live():
            return GateDecision(False, _ENDED)
        return GateDecision(True, live=live)
