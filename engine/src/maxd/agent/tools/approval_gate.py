"""Approvals, decided by the permission policy in every approval mode.

The gate reads the policy fresh on every check (docs/permissions.md):
the applicable categories are the tool's own category plus the resolved
risk category, and Block beats Ask, which beats Allow, across them. An
explicit Ask or Block applies in Full Auto too; Inherit keeps the run's
saved mode deciding. A SOUL.md write always asks unless blocked, and so
does giving a page a file the run did not download itself, and so does
a memory, goal or schedule write in a tainted conversation, which then
carries the Memory category for that check (task 319). A ``web_fetch``
in a tainted conversation asks too, classified as a send beside web
browsing, because the called server reads the whole address, query
included (task 358); the taint that counts predates the call, so a
clean conversation's first fetch stays passive. An
unreadable policy fails closed for categorized tools, and ``live``
re-reads the policy so a mid-run Block refuses the next step of a
multi-step act. Each check and each ``live`` reads the policy and the
run state in one statement on one connection, off the event loop, so
a locked database waits in a thread and never holds the loop
(task 397).
"""

import asyncio
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import replace
from time import perf_counter
from typing import Protocol

from maxd.agent.gate.classifier import RiskCategory, classify
from maxd.agent.run_context import RunContext
from maxd.agent.taint import asks_when_tainted
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.targets import classifier_target
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.presentation import (
    ApprovalPresentation,
    approval_presentation,
    presentation_json,
)
from maxd.approvals.summary import approval_summary, target_details
from maxd.approvals.types import (
    ApprovalOpenRefusal,
    ApprovalRequest,
    ApprovalResolution,
    ApprovalTitleArgs,
)
from maxd.desktop.protected import (
    PROTECTED_APP_BUNDLE_IDS,
    PROTECTED_INPUT_DENIED,
    REFUSED_APP_BUNDLE_IDS,
    refused_app_message,
)
from maxd.desktop.service import MAX_BUNDLE_IDS, SELF_CONTROL_DENIED
from maxd.diagnostics.current import write_line
from maxd.diagnostics.lines import GateDecision as GateDecisionLine
from maxd.diagnostics.lines import GateReason
from maxd.json_types import JsonObject
from maxd.schedules.models import ApprovalMode
from maxd.store.gate_state import GateState, read_gate_state
from maxd.store.policy import (
    CATEGORIES,
    CategoryId,
    EffectiveResult,
    PolicyCorruptError,
    PolicyStore,
    effective_result,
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
}

#: Set while a check is showing the owner a card, so the sink's line can say
#: ``asked`` rather than a plain ``allowed`` or ``refused``.
_ASKED: ContextVar[bool] = ContextVar("max_gate_asked", default=False)
#: The broker's answer when a card was shown: allow, deny or expired. A support
#: reader needs it to tell "I said no" from "it timed out".
_RESOLUTION: ContextVar[ApprovalResolution | None] = ContextVar("max_gate_resolution", default=None)
#: Why this check refused, so a refusal reads as a Block, an unreadable policy,
#: a run that ended, a hard denial or the owner's own decision.
_REASON: ContextVar[GateReason | None] = ContextVar("max_gate_reason", default=None)

_MAX_FOLDED = frozenset(bundle.casefold() for bundle in MAX_BUNDLE_IDS)
_PROTECTED_FOLDED = frozenset(bundle.casefold() for bundle in PROTECTED_APP_BUNDLE_IDS)
_REFUSED_FOLDED = frozenset(bundle.casefold() for bundle in REFUSED_APP_BUNDLE_IDS)

_RISK: dict[RiskCategory, CategoryId] = {
    RiskCategory.PAYMENT: "payment",
    RiskCategory.SEND: "send",
    RiskCategory.DELETE: "delete",
    RiskCategory.SYSTEM_SETTINGS: "system_settings",
    # An unreadable click asks under the send choice: no wire category
    # names it, and a form commit it might be is most often a send.
    RiskCategory.UNKNOWN: "send",
}

_ENDED = "This run has ended. The action was not taken."


#: Goal and schedule writes have no category of their own; while the
#: conversation is tainted they take Memory for that check, because a
#: goal or a schedule is something Max keeps beyond this chat and the
#: danger is outside text saving itself (lead decision, task 319).
_TAINTED_MEMORY_TOOLS = frozenset({"goal_create", "goal_update_progress", "schedule_create"})


def _line_category(tool: str, target: ToolTarget, tainted: bool) -> CategoryId | None:
    """The category the sink's gate line names: the primary one, else the first.

    A goal tool has no category at all, so its line carries none rather than
    failing the check it reports on.
    """
    categories, primary = _applicable(tool, target, tainted)
    if primary is not None:
        return primary
    return categories[0] if categories else None


def _tool_category(tool: str, tainted: bool) -> CategoryId | None:
    """The tool's own category; goal and schedule tools have none of
    their own (risk only), except a tainted write, which is Memory.

    ``web_fetch`` reads a page over plain HTTP, so it is web browsing like the
    browser tools: a Block refuses it and an Ask asks (task 325 review).
    """
    if tool.startswith("browser_") or tool == "web_fetch":
        return "web_browsing"
    if tool == "fill_secret":
        # A fill can sign in, so it is web browsing on the top-level host.
        return "web_browsing"
    if tool.startswith("desktop_"):
        return "desktop_control"
    if tool.startswith("memory_"):
        return "memory"
    if tainted and tool in _TAINTED_MEMORY_TOOLS:
        return "memory"
    return None


def _risk_categories(tool: str, target: ToolTarget, tainted: bool) -> tuple[CategoryId, ...]:
    """The risk categories a call carries, beyond its tool category."""
    risks: set[CategoryId] = set()
    if tool == "memory_write" and target.name == "soul":
        # A SOUL.md write changes standing behavior: system settings on top
        # of memory, so a Block on either refuses it.
        risks.add("system_settings")
    else:
        classified = _RISK.get(classify(classifier_target(tool, target)).category)
        if classified is not None:
            risks.add(classified)
    if tool == "web_fetch" and tainted:
        # The called server reads the whole address, path and query, so
        # a fetch chosen after outside text entered can carry data out:
        # it is a send beside web browsing, never instead of it, so a
        # Block on either refuses it (task 358).
        risks.add("send")
    return tuple(category for category in CATEGORIES if category in risks)


def _applicable(
    tool: str, target: ToolTarget, tainted: bool
) -> tuple[tuple[CategoryId, ...], CategoryId | None]:
    """Applicable categories in catalog order, and the most specific one.

    The most specific is the resolved risk category when there is one,
    else the tool category; it drives the card's summary and the single
    ``category`` older readers see. A tainted ``web_fetch`` is a send
    first, however many other categories it also carries.
    """
    own = _tool_category(tool, tainted)
    risks = _risk_categories(tool, target, tainted)
    found = {category for category in (own, *risks) if category is not None}
    if tool == "web_fetch" and tainted:
        primary: CategoryId | None = "send"
    else:
        primary = risks[0] if risks else own
    return tuple(category for category in CATEGORIES if category in found), primary


def _effective_taint(run: RunContext, tool: str) -> bool:
    """The taint the gate judges ``tool`` by.

    ``web_fetch`` is judged by the taint from before its own call: the
    wrapper marks before the handler runs, and that mark must not make
    a clean conversation's first fetch a send (task 358). Outside a
    wrapped call there is no snapshot and the latch decides, as it does
    for every other tool.
    """
    if tool == "web_fetch":
        before = run.taint.tainted_before_call()
        if before is not None:
            return before
    return run.taint.is_set()


def _never_asks(tool: str) -> bool:
    """``memory_recall`` reads the owner's own past chats: a Memory
    Block refuses it, but an Ask never turns the read into a card."""
    return tool == "memory_recall"


def _always_asks(tool: str, target: ToolTarget) -> bool:
    """A SOUL.md write asks in every mode, Full Auto included (owner
    decision 2026-12-11). A Block still refuses it; an Allow or the mode
    cannot relax it below Ask. So does giving a page a file the run did
    not download itself (task 327): the upload happens after the run read
    a web page, so the instruction may have come from the page, and a file
    that leaves the Mac cannot be taken back. A file the run downloaded
    itself reaches the gate as ``upload_run_file``, never ``upload``."""
    if tool == "memory_write" and target.name == "soul":
        return True
    # Loading an extension is code that sees every page and every sign-in and is
    # loaded again at each start (task 560): both cards are asked in every mode.
    if tool == "browser_extension_load" and target.action in ("install", "persistence"):
        return True
    return tool == "browser_upload" and target.action == "upload"


def _blocking_category(
    state: GateState, categories: tuple[CategoryId, ...], mode: ApprovalMode
) -> CategoryId | None:
    """The first applicable Block in catalog order, from one snapshot.

    An unreadable policy blocks categorized tools, reported against
    their first applicable category.
    """
    if not categories:
        return None
    if state.policy is None:
        return categories[0]
    for category in categories:
        if effective_result(category, state.policy.choice_for(category), mode) == "block":
            return category
    return None


def _blocked_reason(category: CategoryId) -> str:
    return f"Blocked by permissions: {category}. Do not retry this or an equivalent action."


class RunLiveness(Protocol):
    def is_live(self, run: RunContext) -> bool: ...


def _redacted_presentation(
    run: RunContext, presentation: ApprovalPresentation
) -> ApprovalPresentation:
    """The card with the run's filled secrets redacted from its title args and rows."""
    redact = run.activity.redact
    args = presentation.title_args
    return replace(
        presentation,
        title_args=ApprovalTitleArgs(
            site=redact(args.site),
            app=redact(args.app),
            control=redact(args.control),
            goal=redact(args.goal),
            file=redact(args.file),
        ),
        details=tuple(
            replace(detail, value=redact(detail.value)) for detail in presentation.details
        ),
    )


def _redacted_details(run: RunContext, details: JsonObject) -> JsonObject:
    """``details`` with every string (and every string in a list) redacted
    through the run's filled secrets."""
    redacted: JsonObject = {}
    for key, value in details.items():
        if isinstance(value, str):
            redacted[key] = run.activity.redact(value)
        elif isinstance(value, list):
            redacted[key] = [
                run.activity.redact(item) if isinstance(item, str) else item for item in value
            ]
        else:
            redacted[key] = value
    return redacted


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
        Inherit never asks, so its batches run whole -- except a tainted
        ``web_fetch``, which asks as a send in every mode (task 358). A
        Block or an unreadable policy is not an ask: ``check`` refuses
        that step.
        """
        tainted = _effective_taint(run, tool)
        risks = _risk_categories(tool, target, tainted)
        if not risks:
            return False
        categories, _ = _applicable(tool, target, tainted)
        try:
            policy = self.policy.read()
        except PolicyCorruptError:
            return False
        results = {
            category: gate_result(category, policy.choice_for(category), run.approval_mode, tainted)
            for category in categories
        }
        if "block" in results.values():
            return False
        return asks_when_tainted(tool, tainted) or any(results[risk] == "ask" for risk in risks)

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        """The gate's answer, and one sink line for it.

        A check cancelled while it waits (a stop, the watchdog or shutdown
        ends the run; the broker expires the open card) still writes its
        line: resolution ``expired`` when a card was open, reason ``ended``.
        """
        tainted = _effective_taint(run, tool)
        tokens = (_ASKED.set(False), _RESOLUTION.set(None), _REASON.set(None))
        try:
            decision = await self._decide(run, tool, target)
        except asyncio.CancelledError:
            if _ASKED.get():
                _RESOLUTION.set("expired")
            _REASON.set("ended")
            self._write_line(run, tool, target, tainted, False)
            raise
        else:
            if not decision.allowed and (reason := _REASON.get()) is not None:
                note_step_refusal(_STEP_REASONS[reason])
            self._write_line(run, tool, target, tainted, decision.allowed)
        finally:
            _ASKED.reset(tokens[0])
            _RESOLUTION.reset(tokens[1])
            _REASON.reset(tokens[2])
        return decision

    def _write_line(
        self, run: RunContext, tool: str, target: ToolTarget, tainted: bool, allowed: bool
    ) -> None:
        """The sink's gate line, from what this check recorded in its context."""
        write_line(
            GateDecisionLine(
                run.run_id,
                self.broker.take_decision_request(run.run_id),
                tool,
                "asked" if _ASKED.get() else ("allowed" if allowed else "refused"),
                _line_category(tool, target, tainted),
                _RESOLUTION.get(),
                _REASON.get(),
            )
        )

    async def _decide(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        tainted = _effective_taint(run, tool)
        categories: tuple[CategoryId, ...]
        primary: CategoryId | None
        categories, primary = _applicable(tool, target, tainted)
        mode = run.approval_mode

        def live() -> bool:
            # Every allowed decision carries ``live`` so each step of a
            # multi-step act re-checks after a Stop and after a policy
            # change to Block, not only approved risky steps. One
            # snapshot read; callers on the event loop run it in a
            # thread (``refusal_off_loop``, the drivers' step checks),
            # and the desktop driver already calls it on its worker.
            if not self.tokens.is_live(run):
                return False
            state = self._snapshot(run)
            return state.running and _blocking_category(state, categories, mode) is None

        if not self.tokens.is_live(run):
            _REASON.set("ended")
            return GateDecision(False, _ENDED)
        # Bundle IDs compare case-folded: Launch Services resolves them
        # case-insensitively, so a wrong-case ID is the same app (task 323).
        bundle = (target.app_bundle_id or "").casefold()
        if tool == "desktop_act" and bundle in _MAX_FOLDED:
            # Hard deny: no policy choice or approval overrides it.
            _REASON.set("hard_deny")
            return GateDecision(False, SELF_CONTROL_DENIED)
        if tool == "desktop_act" and bundle in _PROTECTED_FOLDED:
            # Hard deny: native input into a protected app, always (task 226).
            _REASON.set("hard_deny")
            return GateDecision(False, PROTECTED_INPUT_DENIED)
        if tool == "desktop_act" and target.app_bundle_id and bundle in _REFUSED_FOLDED:
            # Hard deny: a refused system agent never reaches a card, so
            # Ask mode cannot approve what the driver would refuse anyway
            # (task 323 round 2). One message with the driver.
            _REASON.set("hard_deny")
            return GateDecision(False, refused_app_message(target.app_bundle_id))
        forced = _always_asks(tool, target) or asks_when_tainted(tool, tainted)
        if primary is None and not forced:
            return GateDecision(True, live=live)
        if primary is None:
            # A tainted-ask tool with no category of its own still asks
            # (task 319 round 2): it carries Memory for that check, like
            # the goal and schedule writes, so it can never skip the card.
            memory: CategoryId = "memory"
            categories, primary = (memory,), memory
        # One snapshot, off the loop: the policy and the run state the
        # decision below rests on. ``live`` re-reads before each step,
        # so a Block landing after this snapshot still refuses there.
        state = await asyncio.to_thread(self._snapshot, run)
        if state.policy is None:
            _REASON.set("policy_unreadable")
            return GateDecision(
                False,
                "The permission policy is unreadable, so this is blocked "
                f"({categories[0]}). Do not retry this or an equivalent action.",
            )
        results: dict[CategoryId, EffectiveResult] = {
            category: gate_result(category, state.policy.choice_for(category), mode, tainted)
            for category in categories
        }
        blocking: CategoryId | None = next((c for c in categories if results[c] == "block"), None)
        if blocking is not None:
            _REASON.set("block")
            return GateDecision(False, _blocked_reason(blocking))
        if not forced and ("ask" not in results.values() or _never_asks(tool)):
            if not self.tokens.is_live(run) or not state.running:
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
        _ASKED.set(True)
        started = perf_counter()
        started_at = utc_now_iso()
        # The summary and details are owner-facing, and the target can
        # carry a filled secret (a page echo, a field name): redact them
        # — and the card built from the same target — through the run's
        # ledger before they reach a card or the trail.
        details = _redacted_details(run, target_details(target))
        summary = run.activity.redact(approval_summary(primary, details))
        presentation = _redacted_presentation(run, approval_presentation(tool, primary, target))
        details["presentation"] = presentation_json(presentation)
        try:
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
        except asyncio.CancelledError:
            record_cancelled_approval_step(run, tool, target, started_at, started)
            raise
        if status not in ("allowed", "denied", "expired"):
            # No card opened, so the owner was never asked: the line must
            # not say ``asked`` and the answer must not claim a decision.
            # There was no wait to record either, except a card that could
            # not open because the run ended: that records as stopped,
            # like the refusal it answers with.
            _ASKED.set(False)
            if status == "not_running":
                record_approval_step(run, tool, target, None, started_at, started)
            return await self._refused_without_card(run, categories, primary, summary, status)
        _RESOLUTION.set(status)
        record_approval_step(run, tool, target, status, started_at, started)
        # One fresh snapshot after the wait, off the loop. A Block that
        # landed while waiting (expiring this card) refuses as a Block,
        # not as an owner decision, and never dispatches.
        state = await asyncio.to_thread(self._snapshot, run)
        blocking = _blocking_category(state, categories, run.approval_mode)
        if blocking is not None:
            _REASON.set("block")
            return GateDecision(False, _blocked_reason(blocking))
        if status != "allowed":
            _REASON.set("owner" if status == "denied" else "expired")
            return GateDecision(
                False,
                f"The owner did not approve this: {summary}. "
                "Do not retry this or an equivalent action.",
            )
        if not self.tokens.is_live(run) or not state.running:
            _REASON.set("ended")
            return GateDecision(False, _ENDED)
        return GateDecision(True, live=live)

    async def _refused_without_card(
        self,
        run: RunContext,
        categories: tuple[CategoryId, ...],
        primary: CategoryId,
        summary: str,
        refusal: ApprovalOpenRefusal,
    ) -> GateDecision:
        """The truthful refusal when no card opened (task 424)."""
        match refusal:
            case "blocked":
                # A Block landed between the policy read and the card
                # opening; the store left no pending card to allow.
                _REASON.set("block")
                # One fresh snapshot, off the loop (task 397).
                state = await asyncio.to_thread(self._snapshot, run)
                blocking = _blocking_category(state, categories, run.approval_mode)
                return GateDecision(False, _blocked_reason(blocking or primary))
            case "not_running":
                _REASON.set("ended")
                return GateDecision(False, _ENDED)
            case "already_pending":
                _REASON.set("already_asking")
                return GateDecision(
                    False,
                    "Another approval card for this run is already waiting for "
                    "the owner, so this action was not shown to them and was "
                    f"not taken: {summary}. Do not retry it until that card "
                    "is decided.",
                )
            case "earlier_denied":
                _REASON.set("owner")
                return GateDecision(
                    False,
                    "The owner denied an earlier approval in this run, so no "
                    f"new card was shown for this action: {summary}. "
                    "Do not retry this or an equivalent action.",
                )
            case "earlier_expired":
                _REASON.set("expired")
                return GateDecision(
                    False,
                    "An earlier approval in this run expired unanswered, so "
                    f"no new card was shown for this action: {summary}. "
                    "Do not retry this or an equivalent action.",
                )
