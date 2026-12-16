"""Device-authenticated activity feed route."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from maxd.activity import (
    ActivityActionKind,
    ActivityIcon,
    ActivityKind,
    ActivityState,
    ActivityTitleKind,
)
from maxd.api.approvals import ApprovalTitleArgsOut
from maxd.api.diagnostic_codes import RefusalReason, ToolStepKind
from maxd.approvals.types import ApprovalTitleKey
from maxd.engine_message_copy import EngineMessageKind
from maxd.response_model import ResponseModel
from maxd.run_error_detail import RunErrorDetail, error_detail
from maxd.store.activity import ActivityStore
from maxd.store.conversations import EngineTitleKind
from maxd.store.runs import RunStore
from maxd.tool_steps import (
    ToolStepCounts,
    ToolStepEvent,
    ToolStepOutcome,
    ToolStepReason,
    group_steps,
)


class ActivityRefusalOut(ResponseModel):
    """The last step refused before any card in a run (task 387).

    ``reason`` is the closed refusal kind; ``title_key`` and
    ``title_args`` name the step the way its approval card would have,
    so the apps word it in the owner's language. No page text, path or
    typed value rides here. Additive: older clients ignore the field.
    """

    reason: RefusalReason
    title_key: ApprovalTitleKey = "generic"
    title_args: ApprovalTitleArgsOut = ApprovalTitleArgsOut()


class ActivityItemOut(ResponseModel):
    """One activity timeline row: what Max did in a run, or is doing.

    ``approval_id`` names the approval a waiting or running run asked for
    and has not had answered, so the apps can open it; every other row
    carries ``None``.

    ``state`` says what the row is: ``waiting`` while the approval is
    pending, ``running`` while the run is still in flight (only with
    ``include_running=true``), then ``finished``, ``failed`` or
    ``interrupted`` once the run ends.
    ``approval_summary`` carries the raw approval summary without the
    English prefix in ``detail``, so the apps can format their own
    localized prefix around it; every other row carries ``None``.
    ``detail`` keeps the English sentence for older clients.

    ``title_kind`` says what ``title`` is: the run's prompt, or one of
    the engine's own fallbacks (``scheduled`` and ``chat`` when no prompt
    is left, ``restarted`` when a restart cut the run short,
    ``memory_tidy`` for the memory tidy run). The apps format the
    fallbacks from their catalog; ``title`` keeps the English text for
    older clients.

    ``actions`` says what Max did, one kind per kind of tool the run used,
    in the order it used them; the apps localize the kinds, so no raw tool
    id reaches the screen. It is empty for a waiting, failed or
    interrupted row. ``detail`` keeps the raw tool ids for older clients.

    ``conversation_title`` is the side chat's own title and
    ``is_main_chat`` says the run belongs to the owner's main chat, so a
    row named by what was asked can still say which chat it came from.
    Older clients ignore both keys.

    ``subagents`` counts the sub-agents the run started (task 547); their
    work shows in ``actions``. Older clients ignore the key.
    """

    id: str
    conversation_id: str
    kind: ActivityKind
    title: str
    title_kind: ActivityTitleKind
    detail: str
    icon: ActivityIcon
    time: str
    approval_id: str | None
    state: ActivityState
    approval_summary: str | None
    error_code: str | None
    error_detail: RunErrorDetail | None
    engine_title_kind: EngineTitleKind | None
    actions: list[ActivityActionKind]
    conversation_title: str | None
    is_main_chat: bool
    subagents: int = 0
    #: The run was cut off and may be resumed (task 333); additive.
    can_resume: bool = False
    #: The last pre-card refusal in the run (task 387); additive.
    refusal: ActivityRefusalOut | None = None
    #: The stored outcome line and narrative (task 539), optional so
    #: older apps ignore them; ``None`` before they were recorded.
    outcome: str | None = None
    narrative: str | None = None
    #: What ``outcome`` is when the engine wrote it itself (task 684):
    #: the ideas run's fixed reply, so the apps localize the row's
    #: second line. Absent otherwise, like ``preview_kind``.
    outcome_kind: EngineMessageKind | None = Field(
        default=None, exclude_if=lambda kind: kind is None
    )


class ToolStepCountsOut(ResponseModel):
    """How much a step touched, where the call itself said so."""

    results: int | None = None
    files: int | None = None
    tabs: int | None = None
    items: int | None = None


class ToolStepOut(ResponseModel):
    """One recorded step: an account plus technical details, never
    raw arguments, secrets or page text (tasks 548 and 539)."""

    call_id: str
    agent: int
    depth: int
    kind: ToolStepKind
    tool: str
    target: str | None
    outcome: ToolStepOutcome
    reason: ToolStepReason | None
    counts: ToolStepCountsOut
    started_at: str
    duration_ms: int | None


class RunStepGroupOut(ResponseModel):
    """One agent's steps: agent 0 is MAIN, 1.. are SUBAGENT 01.. in
    start order."""

    agent: int
    steps: list[ToolStepOut]


class RunStepsOut(ResponseModel):
    """A run's steps, grouped by agent (task 539)."""

    run_id: str
    groups: list[RunStepGroupOut]


def _step_out(step: ToolStepEvent) -> ToolStepOut:
    counts: ToolStepCounts = step.counts
    return ToolStepOut(
        call_id=step.call_id,
        agent=step.agent,
        depth=step.depth,
        kind=step.kind,
        tool=step.tool,
        target=step.target,
        outcome=step.outcome,
        reason=step.reason,
        counts=ToolStepCountsOut(
            results=counts.results, files=counts.files, tabs=counts.tabs, items=counts.items
        ),
        started_at=step.started_at,
        duration_ms=step.duration_ms,
    )


def register_activity(router: APIRouter, store: ActivityStore, run_store: RunStore) -> None:
    """Register ``GET /v1/activity`` and the run-steps route."""

    @router.get("/v1/activity")
    def list_activity(
        limit: Annotated[int, Query(ge=1, le=200)],
        include_running: Annotated[bool, Query()] = False,
    ) -> list[ActivityItemOut]:
        # An app opts in to running rows: one that predates the state
        # fails to decode the whole feed on it, so it never gets one.
        items = store.list_items_with_running(limit) if include_running else store.list_items(limit)
        return [
            ActivityItemOut(
                id=item.id,
                conversation_id=item.conversation_id,
                kind=item.kind,
                title=item.title,
                title_kind=item.title_kind,
                detail=item.detail,
                icon=item.icon,
                time=item.time,
                approval_id=item.approval_id,
                state=item.state,
                approval_summary=item.approval_summary,
                error_code=item.error_code,
                error_detail=error_detail(item.error_code, item.detail, item.resets_at)
                if item.error_code
                else None,
                engine_title_kind=item.engine_title_kind,
                actions=list(item.actions),
                conversation_title=item.conversation_title,
                is_main_chat=item.is_main_chat,
                subagents=item.subagents,
                can_resume=item.can_resume,
                refusal=(
                    ActivityRefusalOut(
                        reason=item.refusal.reason,
                        title_key=item.refusal.title_key,
                        title_args=ApprovalTitleArgsOut.model_validate(item.refusal.title_args),
                    )
                    if item.refusal is not None
                    else None
                ),
                outcome=item.outcome,
                narrative=item.narrative,
                outcome_kind=item.outcome_kind,
            )
            for item in items
        ]

    @router.get("/v1/runs/{run_id}/steps")
    def list_run_steps(run_id: str) -> RunStepsOut:
        # Behind the activity_run_steps feature: an app asks only
        # when the engine lists it, so older engines keep working.
        steps = run_store.list_tool_steps(run_id)
        if steps is None:
            raise HTTPException(status_code=404, detail="run not found")
        return RunStepsOut(
            run_id=run_id,
            groups=[
                RunStepGroupOut(agent=agent, steps=[_step_out(step) for step in group])
                for agent, group in group_steps(steps)
            ],
        )
