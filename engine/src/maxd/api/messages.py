"""Message responses, with the failure of a reply that never arrived.

A run that ends in error stores no assistant message, so the chat would show
only the owner's line after a restart. The messages route attaches that run's
terminal error to the user message that started it. The pairing is a pure
function over stored rows; the adapter below reads the rows and calls it.
"""

from bisect import bisect_left
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from maxd.agent.resume_note import resumable_error
from maxd.api.reply_out import reply_out
from maxd.api.responses import (
    ChatRunState,
    MessageAttachmentOut,
    MessageFailureOut,
    MessageOut,
    location_out,
)
from maxd.attachments.records import AttachmentRecord
from maxd.engine_message_copy import engine_message_kind
from maxd.providers.base import ErrorCode
from maxd.rich_items import SkillProposalCard, decode_items
from maxd.run_error_detail import error_detail
from maxd.store import ConversationStore, RunStore
from maxd.store.conversations import Conversation, Message
from maxd.store.run_resume import resumable_context_ids, resume_origins, resume_root
from maxd.store.runs import Run
from maxd.turn_location import decode_location

USER_ROLE = "user"
ASSISTANT_ROLE = "assistant"
ERROR_STATUS = "error"


@dataclass(frozen=True, slots=True)
class RunFailure:
    """A run that ended in error, with where it started and why."""

    started_at: str
    code: ErrorCode
    message: str
    can_resume: bool = False


def failures_for_messages(
    messages: Sequence[Message], failures: Sequence[RunFailure]
) -> dict[str, MessageFailureOut]:
    """Map each user message whose run failed without a reply to that failure.

    A user message owns the time until the user next speaks, so a run that
    started in that window belongs to it. A done run stores an assistant
    message there, and then the message keeps no failure. Bisect over the
    sorted assistant and failure times keeps a long chat linearithmic;
    the nested scans this replaces were quadratic in its length.
    """
    ordered = sorted(messages, key=lambda message: (message.created_at, message.id))
    assistant_times = sorted(
        message.created_at for message in ordered if message.role == ASSISTANT_ROLE
    )
    ordered_failures = sorted(failures, key=lambda failure: failure.started_at)
    failure_times = [failure.started_at for failure in ordered_failures]
    result: dict[str, MessageFailureOut] = {}
    end: str | None = None
    for message in reversed(ordered):
        if message.role != USER_ROLE:
            continue
        start = message.created_at
        reply = bisect_left(assistant_times, start)
        has_reply = reply < len(assistant_times) and (end is None or assistant_times[reply] < end)
        if not has_reply:
            first = bisect_left(failure_times, start)
            if first < len(ordered_failures) and (end is None or failure_times[first] < end):
                failure = ordered_failures[first]
                result[message.id] = MessageFailureOut(
                    code=failure.code,
                    message=failure.message,
                    error_detail=error_detail(failure.code, failure.message, None),
                    can_resume=failure.can_resume,
                )
        end = start
    return result


def _chat_resumes(
    messages: Sequence[Message], runs: Sequence[Run], origins: Mapping[str, str]
) -> dict[str, Run]:
    """The current attempt for each resumed owner message, keyed by message id.

    Follow links from chain tips, not timestamps: a clock change cannot
    make a spent attempt current. Scheduled event rows remain anchored
    to their slot for the feed and notification links.
    """
    if not origins:
        return {}
    owners = {
        message.run_id: message.id
        for message in messages
        if message.role == USER_ROLE and message.kind != "scheduled_event"
    }
    spent = set(origins.values())
    attempts: dict[str, Run] = {}
    for run in runs:
        if run.id in origins and run.id not in spent:
            owner = owners.get(resume_root(origins, run.id))
            if owner is not None:
                attempts[owner] = run
    return attempts


def _message_runs(
    messages: Sequence[Message],
    run_store: RunStore,
    conversation_id: str,
    resume_supported: bool = True,
) -> tuple[dict[str, Run], dict[str, MessageFailureOut]]:
    """Pair each owner message with its current resume and any failure.

    A resume run (task 333) stores no owner message: its failure belongs to
    the original's, through any chain of resumes, and the newest run's
    failure wins, so a cut-off resume shows its own error and resume.
    ``resume_supported`` is false under a provider that cannot resume.
    """
    linked = {message.run_id: message.id for message in messages if message.role == USER_ROLE}
    answered = _answered_message_ids(messages)
    origins = resume_origins(run_store.database_path, conversation_id)
    runs = run_store.list_runs(conversation_id)
    resumes = _chat_resumes(messages, runs, origins)
    legacy: list[RunFailure] = []
    failures: dict[str, MessageFailureOut] = {}
    error_runs = [run for run in runs if run.status == ERROR_STATUS]
    errors = run_store.terminal_errors([run.id for run in error_runs])
    resumable = (
        resumable_context_ids(run_store.database_path, [run.id for run in error_runs])
        if resume_supported
        else set[str]()
    )
    for run in error_runs:
        error = errors.get(run.id)
        if error is None:
            continue
        can_resume = run.id in resumable and resumable_error(error.code, error.message)
        message_id = linked.get(resume_root(origins, run.id))
        if message_id is None:
            legacy.append(RunFailure(run.created_at, error.code, error.message, can_resume))
        elif message_id not in answered and resumes.get(message_id, run).id == run.id:
            failures[message_id] = MessageFailureOut(
                code=error.code,
                message=error.message,
                error_detail=error_detail(error.code, error.message, error.resets_at),
                can_resume=can_resume,
            )
    failures.update(failures_for_messages([m for m in messages if m.run_id is None], legacy))
    return resumes, failures


def _answered_message_ids(messages: Sequence[Message]) -> set[str]:
    """User messages an assistant reply already answers.

    A resumed run (task 333) stores its reply after the original prompt
    with no new user message between, so the cut-off failure it replaced
    is no longer shown.
    """
    answered: set[str] = set()
    pending: str | None = None
    for message in messages:
        if message.role == USER_ROLE:
            pending = message.id
        elif message.role == ASSISTANT_ROLE and pending is not None:
            answered.add(pending)
            pending = None
    return answered


def _run_state(message: Message, failed: bool, resume: Run | None) -> ChatRunState | None:
    if resume is not None:
        return cast(ChatRunState, resume.status)
    if message.role == USER_ROLE and message.run_id is not None:
        return "error" if failed else cast(ChatRunState | None, message.run_status)
    return None


def _skill_card(message: Message, references: Mapping[str, str]) -> SkillProposalCard | None:
    if message.role != USER_ROLE or message.run_id is None:
        return None
    proposal_id = references.get(message.run_id)
    return SkillProposalCard(proposal_id=proposal_id) if proposal_id is not None else None


def message_responses(
    conversation_store: ConversationStore,
    run_store: RunStore,
    conversation: Conversation,
    attachments: Mapping[str, Sequence[AttachmentRecord]],
    resume_supported: bool = True,
    *,
    pending_skills: Callable[[str], Mapping[str, str]] | None = None,
) -> list[MessageOut]:
    """A chat's messages, with current run state and files grouped by message id."""
    messages = conversation_store.list_messages(conversation.id)
    resumes, failures = _message_runs(messages, run_store, conversation.id, resume_supported)
    references: Mapping[str, str] = (
        pending_skills(conversation.id)
        if pending_skills is not None and conversation.origin == "chat"
        else {}
    )
    by_id = {message.id: message for message in messages}
    return [
        MessageOut(
            id=message.id,
            conversation_id=message.conversation_id,
            role=message.role,
            text=message.text,
            created_at=message.created_at,
            failure=failures.get(message.id),
            run_id=resume.id if resume else message.run_id,
            run_state=_run_state(message, message.id in failures, resume),
            steered_into=message.steered_into,
            text_kind=engine_message_kind(
                conversation.title_kind, position, message.role, message.text
            ),
            items_schema=message.items_schema if items else None,
            items=items,
            skill_proposal=_skill_card(message, references),
            reply_to=reply_out(message, by_id),
            attachments=[
                MessageAttachmentOut(
                    id=record.id,
                    kind=record.kind,
                    name=record.name,
                    byte_size=record.byte_size,
                    width=record.width,
                    height=record.height,
                )
                for record in attachments.get(message.id, ())
            ],
            kind="scheduled_event" if message.kind == "scheduled_event" else None,
            location=location_out(decode_location(message.location_json)),
        )
        for position, message in enumerate(messages, start=1)
        for resume in [resumes.get(message.id)]
        for items in [decode_items(message.items_json, message.items_schema)]
    ]
