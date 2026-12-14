"""Approvals, decided by the permission policy in every approval mode.

The gate reads the policy fresh on every check (docs/permissions.md):
the applicable categories are the tool's own category plus the resolved
risk category, and Block beats Ask, which beats Allow, across them. An
explicit Ask or Block applies in Full Auto too; Inherit keeps the run's
saved mode deciding. A SOUL.md write always asks unless blocked, and so
does giving a page a file the run did not download itself. An
unreadable policy fails closed for categorized tools, and ``live``
re-reads the policy so a mid-run Block refuses the next step of a
multi-step act. Each check and each ``live`` reads the policy and the
run state in one statement on one connection, off the event loop, so
a locked database waits in a thread and never holds the loop
(task 397).
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace
from time import perf_counter
from typing import Protocol

from maxd.agent.gate.classifier import RiskCategory, classify
from maxd.agent.run_context import RunContext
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


@dataclass(frozen=True, slots=True)
class _Outcome:
    """One check's answer and what its sink line says about it.

    ``asked`` is whether the owner was shown a card, so the line can say
    ``asked`` rather than a plain ``allowed`` or ``refused``; ``resolution``
    is the broker's answer when a card was shown (a support reader needs
    it to tell "I said no" from "it timed out"), ``request_id`` the device
    request that decided it, and ``reason`` why the check refused.
    """

    decision: GateDecision
    asked: bool = False
    resolution: ApprovalResolution | None = None
    request_id: str | None = None
    reason: GateReason | None = None


_MAX_FOLDED = frozenset(bundle.casefold() for bundle in MAX_BUNDLE_IDS)
_PROTECTED_FOLDED = frozenset(bundle.casefold() for bundle in PROTECTED_APP_BUNDLE_IDS)
_REFUSED_FOLDED = frozenset(bundle.casefold() for bundle in REFUSED_APP_BUNDLE_IDS)

_RISK: dict[RiskCategory, CategoryId] = {
    RiskCategory.PAYMENT: "payment",
    RiskCategory.SEND: "send",
    RiskCategory.DELETE: "delete",
    RiskCategory.SYSTEM_SETTINGS: "system_settings",
}

_ENDED = "This run has ended. The action was not taken."


def _line_category(tool: str, target: ToolTarget) -> CategoryId | None:
    """The category the sink's gate line names: the primary one, else the first.

    A goal tool has no category at all, so its line carries none rather than
    failing the check it reports on.
    """
    categories, primary = _applicable(tool, target)
    if primary is not None:
        return primary
    return categories[0] if categories else None


def _tool_category(tool: str) -> CategoryId | None:
    """The tool's own category; goal tools have none, risk only.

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
    return None


def _applicable(tool: str, target: ToolTarget) -> tuple[tuple[CategoryId, ...], CategoryId | None]:
    """Applicable categories in catalog order, and the most specific one.

    The most specific is the resolved risk category when there is one,
    else the tool category; it drives the card's summary and the single
    ``category`` older readers see.
    """
    own = _tool_category(tool)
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


def _card(
    run: RunContext, tool: str, target: ToolTarget, primary: CategoryId
) -> tuple[str, JsonObject, ApprovalPresentation]:
    """The card's summary, details and presentation, secrets redacted.

    The summary and details are owner-facing, and the target can
    carry a filled secret (a page echo, a field name): redact them
    — and the card built from the same target — through the run's
    ledger before they reach a card or the trail.
    """
    details = _redacted_details(run, target_details(target))
    summary = run.activity.redact(approval_summary(primary, details))
    presentation = _redacted_presentation(run, approval_presentation(tool, primary, target))
    details["presentation"] = presentation_json(presentation)
    return summary, details, presentation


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
        risk = _RISK.get(classify(classifier_target(tool, target)).category)
        if risk is None:
            return False
        categories, _ = _applicable(tool, target)
        try:
            policy = self.policy.read()
        except PolicyCorruptError:
            return False
        results = {
            category: effective_result(category, policy.choice_for(category), run.approval_mode)
            for category in categories
        }
        return results.get(risk) == "ask" and "block" not in results.values()

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        """The gate's answer, and one sink line for it.

        A check cancelled while it waits (a stop, the watchdog or shutdown
        ends the run; the broker expires the open card) still writes its
        line, from the answer the broker left behind: the owner's own
        answer when the card was already decided, ``expired`` when it was
        still open, and reason ``ended`` either way.
        """
        try:
            outcome = await self._decide(run, tool, target)
        except asyncio.CancelledError:
            answer = self.broker.take_cancelled_answer(run.run_id)
            self._write_line(
                run,
                tool,
                target,
                _Outcome(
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
        self._write_line(run, tool, target, outcome)
        return outcome.decision

    def _write_line(
        self, run: RunContext, tool: str, target: ToolTarget, outcome: _Outcome
    ) -> None:
        """The sink's gate line, from what this check decided."""
        write_line(
            GateDecisionLine(
                run.run_id,
                outcome.request_id,
                tool,
                "asked"
                if outcome.asked
                else ("allowed" if outcome.decision.allowed else "refused"),
                _line_category(tool, target),
                outcome.resolution,
                outcome.reason,
            )
        )

    def _hard_deny(self, tool: str, target: ToolTarget) -> _Outcome | None:
        """A refusal no policy choice or approval overrides, or ``None``.

        Bundle IDs compare case-folded: Launch Services resolves them
        case-insensitively, so a wrong-case ID is the same app (task 323).
        """
        bundle = (target.app_bundle_id or "").casefold()
        if tool != "desktop_act":
            return None
        if bundle in _MAX_FOLDED:
            return _Outcome(GateDecision(False, SELF_CONTROL_DENIED), reason="hard_deny")
        if bundle in _PROTECTED_FOLDED:
            return _Outcome(GateDecision(False, PROTECTED_INPUT_DENIED), reason="hard_deny")
        if target.app_bundle_id and bundle in _REFUSED_FOLDED:
            # A refused system agent never reaches a card, so Ask mode
            # cannot approve what the driver would refuse anyway (task 323
            # round 2). One message with the driver.
            return _Outcome(
                GateDecision(False, refused_app_message(target.app_bundle_id)),
                reason="hard_deny",
            )
        return None

    async def _decide(self, run: RunContext, tool: str, target: ToolTarget) -> _Outcome:
        categories, primary = _applicable(tool, target)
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
            return _Outcome(GateDecision(False, _ENDED), reason="ended")
        if (denied := self._hard_deny(tool, target)) is not None:
            return denied
        if primary is None:
            return _Outcome(GateDecision(True, live=live))
        # One snapshot, off the loop: the policy and the run state the
        # decision below rests on. ``live`` re-reads before each step,
        # so a Block landing after this snapshot still refuses there.
        state = await asyncio.to_thread(self._snapshot, run)
        if state.policy is None:
            return _Outcome(
                GateDecision(
                    False,
                    "The permission policy is unreadable, so this is blocked "
                    f"({categories[0]}). Do not retry this or an equivalent action.",
                ),
                reason="policy_unreadable",
            )
        results: dict[CategoryId, EffectiveResult] = {
            category: effective_result(category, state.policy.choice_for(category), mode)
            for category in categories
        }
        blocking: CategoryId | None = next((c for c in categories if results[c] == "block"), None)
        if blocking is not None:
            return _Outcome(GateDecision(False, _blocked_reason(blocking)), reason="block")
        if ("ask" not in results.values() or _never_asks(tool)) and not _always_asks(tool, target):
            if not self.tokens.is_live(run) or not state.running:
                return _Outcome(GateDecision(False, _ENDED), reason="ended")
            return _Outcome(GateDecision(True, live=live))
        return await self._ask(run, tool, target, categories, primary, live)

    async def _ask(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        categories: tuple[CategoryId, ...],
        primary: CategoryId,
        live: Callable[[], bool],
    ) -> _Outcome:
        started = perf_counter()
        started_at = utc_now_iso()
        summary, details, presentation = _card(run, tool, target, primary)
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
            return await self._refused_without_card(run, categories, primary, summary, refusal)

        def outcome(decision: GateDecision, reason: GateReason | None) -> _Outcome:
            return _Outcome(decision, True, status, answer.request_id, reason)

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
        blocking = _blocking_category(state, categories, run.approval_mode)
        if blocking is not None:
            return outcome(GateDecision(False, _blocked_reason(blocking)), "block")
        if status != "allowed":
            reason: GateReason = "owner" if status == "denied" else "expired"
            return outcome(
                GateDecision(
                    False,
                    f"The owner did not approve this: {summary}. "
                    "Do not retry this or an equivalent action.",
                ),
                reason,
            )
        if not self.tokens.is_live(run) or not state.running:
            return outcome(GateDecision(False, _ENDED), "ended")
        return outcome(GateDecision(True, live=live), None)

    async def _refused_without_card(
        self,
        run: RunContext,
        categories: tuple[CategoryId, ...],
        primary: CategoryId,
        summary: str,
        refusal: ApprovalOpenRefusal,
    ) -> _Outcome:
        """The truthful refusal when no card opened (task 424)."""
        match refusal:
            case "blocked":
                # A Block landed between the policy read and the card
                # opening; the store left no pending card to allow.
                # One fresh snapshot, off the loop (task 397).
                state = await asyncio.to_thread(self._snapshot, run)
                blocking = _blocking_category(state, categories, run.approval_mode)
                return _Outcome(
                    GateDecision(False, _blocked_reason(blocking or primary)), reason="block"
                )
            case "not_running":
                return _Outcome(GateDecision(False, _ENDED), reason="ended")
            case "already_pending":
                return _Outcome(
                    GateDecision(
                        False,
                        "Another approval card for this run is already waiting for "
                        "the owner, so this action was not shown to them and was "
                        f"not taken: {summary}. Do not retry it until that card "
                        "is decided.",
                    ),
                    reason="already_asking",
                )
            case "earlier_denied":
                return _Outcome(
                    GateDecision(
                        False,
                        "The owner denied an earlier approval in this run, so no "
                        f"new card was shown for this action: {summary}. "
                        "Do not retry this or an equivalent action.",
                    ),
                    reason="owner",
                )
            case "earlier_expired":
                return _Outcome(
                    GateDecision(
                        False,
                        "An earlier approval in this run expired unanswered, so "
                        f"no new card was shown for this action: {summary}. "
                        "Do not retry this or an equivalent action.",
                    ),
                    reason="expired",
                )
