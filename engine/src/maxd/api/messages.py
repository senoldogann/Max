"""Message responses, with the failure of a reply that never arrived.

A run that ends in error stores no assistant message, so the chat would show
only the owner's line after a restart. The messages route attaches that run's
terminal error to the user message that started it. The pairing is a pure
function over stored rows; the adapter below reads the rows and calls it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from maxd.api.responses import ChatRunState, MessageFailureOut, MessageOut
from maxd.engine_message_copy import engine_message_kind
from maxd.providers.base import ErrorCode
from maxd.run_error_detail import error_detail
from maxd.store import ConversationStore, RunStore
from maxd.store.conversations import Conversation, Message

USER_ROLE = "user"
ASSISTANT_ROLE = "assistant"
ERROR_STATUS = "error"


@dataclass(frozen=True, slots=True)
class RunFailure:
    """A run that ended in error, with where it started and why."""

    started_at: str
    code: ErrorCode
    message: str


def _in_window(when: str, start: str, end: str | None) -> bool:
    """True when ``when`` falls in ``[start, end)``; ``None`` ends at infinity."""
    if when < start:
        return False
    return end is None or when < end


def _has_reply(messages: Sequence[Message], start: str, end: str | None) -> bool:
    """True when an assistant message sits between the user message and the next one."""
    return any(
        message.role == ASSISTANT_ROLE and _in_window(message.created_at, start, end)
        for message in messages
    )


def _next_user_time(messages: Sequence[Message], index: int) -> str | None:
    """When the user next spoke after the message at ``index``, if ever."""
    for message in messages[index + 1 :]:
        if message.role == USER_ROLE:
            return message.created_at
    return None


def _first_failure(
    failures: Sequence[RunFailure], start: str, end: str | None
) -> RunFailure | None:
    """The earliest failed run started between the user message and the next one."""
    candidates = [failure for failure in failures if _in_window(failure.started_at, start, end)]
    if not candidates:
        return None
    return min(candidates, key=lambda failure: failure.started_at)


def failures_for_messages(
    messages: Sequence[Message], failures: Sequence[RunFailure]
) -> dict[str, MessageFailureOut]:
    """Map each user message whose run failed without a reply to that failure.

    A user message owns the time until the user next speaks, so a run that
    started in that window belongs to it. A done run stores an assistant
    message there, and then the message keeps no failure.
    """
    ordered = sorted(messages, key=lambda message: (message.created_at, message.id))
    result: dict[str, MessageFailureOut] = {}
    for index, message in enumerate(ordered):
        if message.role != USER_ROLE:
            continue
        end = _next_user_time(ordered, index)
        if _has_reply(ordered, message.created_at, end):
            continue
        failure = _first_failure(failures, message.created_at, end)
        if failure is not None:
            result[message.id] = MessageFailureOut(
                code=failure.code,
                message=failure.message,
                error_detail=error_detail(failure.code, failure.message),
            )
    return result


def conversation_failures(
    messages: Sequence[Message], run_store: RunStore, conversation_id: str
) -> dict[str, MessageFailureOut]:
    """Read a conversation's messages and failed runs, and pair them."""
    linked = {message.run_id: message.id for message in messages if message.role == USER_ROLE}
    legacy: list[RunFailure] = []
    failures: dict[str, MessageFailureOut] = {}
    for run in run_store.list_runs(conversation_id):
        if run.status != ERROR_STATUS:
            continue
        error = run_store.terminal_error(run.id)
        if error is None:
            continue
        message_id = linked.get(run.id)
        if message_id is None:
            legacy.append(RunFailure(run.created_at, error.code, error.message))
        else:
            failures[message_id] = MessageFailureOut(
                code=error.code,
                message=error.message,
                error_detail=error_detail(error.code, error.message),
            )
    failures.update(failures_for_messages([m for m in messages if m.run_id is None], legacy))
    return failures


def _run_state(message: Message, failed: bool) -> ChatRunState | None:
    if message.role == USER_ROLE and message.run_id is not None:
        return "error" if failed else cast(ChatRunState | None, message.run_status)
    return None


def message_responses(
    conversation_store: ConversationStore, run_store: RunStore, conversation: Conversation
) -> list[MessageOut]:
    """A conversation's messages with their run error and engine presentation hints."""
    messages = conversation_store.list_messages(conversation.id)
    failures = conversation_failures(messages, run_store, conversation.id)
    return [
        MessageOut(
            id=message.id,
            conversation_id=message.conversation_id,
            role=message.role,
            text=message.text,
            created_at=message.created_at,
            failure=failures.get(message.id),
            run_id=message.run_id,
            run_state=_run_state(message, message.id in failures),
            text_kind=engine_message_kind(
                conversation.title_kind, position, message.role, message.text
            ),
        )
        for position, message in enumerate(messages, start=1)
    ]
