"""Claim-time plan for a scheduled run queued in its home chat.

A scheduled slot is stored as a ``queued`` run in the schedule's
home chat (task 566) and claimed through the chat queue like an
owner message, so it waits behind an owner run in that chat. What
differs from an owner claim is decided here, at claim time, not when
the slot was stored: the schedule's timezone and desktop need are
read from the schedule as it stands now, and the history is the
home chat's bounded history up to this run's own turn. Split out of
``run_launch`` so that file does not grow.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from maxd.agent.history import HistoryTurn as DigestTurn
from maxd.agent.history import render_turn
from maxd.agent.local_time import system_zone
from maxd.api.run_execute import RunPlan, StartFailure
from maxd.desktop.service import DesktopError
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, ProviderPrompt
from maxd.schedules.history import HistoryTurn, bounded_scheduled_history
from maxd.schedules.models import ApprovalMode, ScheduleOut
from maxd.store import ConversationStore, Run
from maxd.store.conversations import Message
from maxd.store.goals import ScheduleStore
from maxd.store.run_resume import resume_note_for, resume_origins, resume_root
from maxd.store.scheduled_retry_claims import scheduled_retry_origin

#: Builds the run plan for a history: ``RunPlans.chat_plan``.
type ChatPlan = Callable[
    [Callable[[], str], list[ChatMessage], ApprovalMode | None, bool, ModelChoice], RunPlan
]


@dataclass(frozen=True, slots=True)
class ScheduledClaim:
    """What a claimed scheduled run spawns with."""

    plan: RunPlan
    failure: StartFailure | None


def history_up_to(messages: list[Message], run_id: str) -> list[Message]:
    """The chat's turns up to and including ``run_id``'s user turn.

    A waiting message stopped before its turn is history for the
    owner, not a prompt the provider should execute in a later turn,
    so unstarted linked user turns are left out; the claimed run's
    own turn has started and ends the history, so the firing frame
    marks only it.
    """
    history: list[Message] = []
    for message in messages:
        if message.run_id is not None and not message.run_started and message.run_id != run_id:
            continue
        history.append(message)
        if message.run_id == run_id and message.role == "user":
            break
    return history


def scheduled_claim(
    database_path: Path,
    run: Run,
    configured_provider: str,
    desktop_ready: Callable[[], None],
    chat_plan: ChatPlan,
    choice: Callable[[ScheduleOut | None], ModelChoice],
) -> ScheduledClaim:
    """The plan and start failure for a claimed scheduled run.

    The schedule is read now: its timezone is the zone the run reads
    the owner's time in, its pinned model and effort (``choice``)
    override the settings, and a desktop schedule whose desktop is not
    ready fails here, at claim time, with the desktop cause (no
    failure-streak count, one push per cause). A schedule deleted
    while its run waited leaves the system zone and no desktop
    check; the run's prompt, mode and provider were snapshotted on
    its rows when the slot was stored. A provider that changed while
    the run waited fails the start, as a queued chat message's does;
    the slot stays consumed.
    """
    schedule = ScheduleStore(database_path).get(run.schedule_id) if run.schedule_id else None
    failure: StartFailure | None = None
    if schedule is not None and schedule.needs_desktop:
        try:
            desktop_ready()
        except DesktopError as error:
            failure = StartFailure(str(error), True)
    if failure is None and run.provider != configured_provider:
        failure = StartFailure(
            f"Scheduled run requires {run.provider}; Max is configured for {configured_provider}.",
            False,
        )
    chat = run.require_conversation_id()
    messages = ConversationStore(database_path).list_messages(chat)
    note = resume_note_for(database_path, run.id)
    answered = run.id
    if note is not None and (original := scheduled_retry_origin(database_path, run.id)):
        answered = resume_root(resume_origins(database_path, chat), original)
        # A missing legacy prompt may use the resume note, never later owner turns.
        if not any(m.run_id == answered and m.role == "user" for m in messages):
            messages = []
    turns = bounded_scheduled_history(
        [
            HistoryTurn(
                message.role,
                # The tool digest travels with its reply (task 338), as in
                # a chat run's history; bounding still counts whole turns.
                render_turn(
                    DigestTurn(message.id, message.role, message.text, message.tool_digest)
                ).text,
                message.kind == "scheduled_event",
            )
            for message in history_up_to(messages, answered)
        ]
    )
    history = [ChatMessage(turn.role, turn.text) for turn in turns]
    # A resume of a cut-off scheduled run (task 333) stores no prompt of
    # its own: the original slot's prompt is the last user turn, and the
    # note stored with the claim briefs the run. The provider still
    # needs the history to end with a user turn.
    if note is not None and (not history or history[-1].role != "user"):
        history.append(ChatMessage("user", "Continue the interrupted task."))
    zone = partial(str, schedule.timezone) if schedule is not None else system_zone
    # chat_mode None: a scheduled run keeps the base prompt, as when
    # the slot spawned directly (task 439); scheduled=True adds the
    # firing frame.
    plan = chat_plan(zone, history, None, True, choice(schedule))
    if note is not None:
        prompt = plan.prompt

        def briefed() -> ProviderPrompt:
            built = prompt()
            return ProviderPrompt(built.history, built.system.rstrip() + "\n\n" + note + "\n")

        plan = replace(plan, prompt=briefed)
    return ScheduledClaim(plan, failure)
