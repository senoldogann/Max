"""The typed refusals the approval gate records, and its live re-check.

Split from :mod:`maxd.agent.tools.approval_gate` (the 400-line limit):
the gate decides, this module names a pre-card refusal the way its card
would have named it (task 387) and builds the ``live`` callable every
allowed decision carries, with the reason it last refused.
"""

from collections.abc import Callable
from dataclasses import replace
from typing import Protocol

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.gate_categories import blocking_category
from maxd.approvals.presentation import ApprovalPresentation, approval_presentation
from maxd.approvals.types import ApprovalTitleArgs
from maxd.json_types import JsonObject
from maxd.schedules.models import ApprovalMode
from maxd.step_refused import RefusalReason, StepRefusal
from maxd.store.gate_state import GateState
from maxd.store.policy import CategoryId


class RunLiveness(Protocol):
    def is_live(self, run: RunContext) -> bool: ...


def redacted_presentation(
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


def redacted_details(run: RunContext, details: JsonObject) -> JsonObject:
    """``details`` with its strings redacted through the run's filled secrets."""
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


def step_refusal(
    reason: RefusalReason,
    run: RunContext,
    tool: str,
    categories: tuple[CategoryId, ...],
    primary: CategoryId | None,
    target: ToolTarget,
) -> StepRefusal:
    """The typed refusal a pre-card gate refusal records (task 387).

    The step is named the way its card would have named it, from the
    same redacted presentation; ``StepRefusal`` drops the control and
    goal arguments, so no page or owner text enters the event.
    """
    presentation = redacted_presentation(
        run,
        approval_presentation(
            tool, primary or (categories[0] if categories else "system_settings"), target
        ),
    )
    return StepRefusal(reason, categories, presentation.title_key, presentation.title_args)


def live_check(
    tokens: RunLiveness,
    snapshot: Callable[[RunContext], GateState],
    run: RunContext,
    tool: str,
    categories: tuple[CategoryId, ...],
    primary: CategoryId | None,
    target: ToolTarget,
    mode: ApprovalMode,
) -> tuple[Callable[[], bool], Callable[[], StepRefusal | None]]:
    """The ``live`` re-check and why it last refused (task 387).

    Every allowed decision carries ``live`` so each step of a
    multi-step act re-checks after a Stop and after a policy change to
    Block, not only approved risky steps. One snapshot read; event-loop
    callers run it in a thread, and the desktop driver calls it on its
    worker, so why it refused travels in a cell, not a context: a Block
    or an unreadable policy records an event, a run that ended does not.
    """
    refused: list[StepRefusal | None] = [None]

    def live() -> bool:
        if not tokens.is_live(run):
            refused[0] = None
            return False
        state = snapshot(run)
        if not state.running:
            refused[0] = None
            return False
        if blocking_category(state, categories, mode) is not None:
            refused[0] = step_refusal(
                "policy_unreadable" if state.policy is None else "blocked_by_policy",
                run,
                tool,
                categories,
                primary,
                target,
            )
            return False
        refused[0] = None
        return True

    return live, lambda: refused[0]
