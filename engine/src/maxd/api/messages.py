"""Message responses, with the failure of a reply that never arrived.

A run that ends in error stores no assistant message, so the chat would show
only the owner's line after a restart. The messages route attaches that run's
terminal error to the user message that started it. The pairing is a pure
function over stored rows; the adapter below reads the rows and calls it.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from maxd.api.responses import MessageFailureOut, MessageOut
from maxd.engine_message_copy import engine_message_kind
from maxd.providers.base import Error, ErrorCode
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
    failures: list[RunFailure] = []
    for run in run_store.list_runs(conversation_id):
        if run.status != ERROR_STATUS:
            continue
        error = run_store.terminal_error(run.id)
        if isinstance(error, Error):
            failures.append(
                RunFailure(started_at=run.created_at, code=error.code, message=error.message)
            )
    return failures_for_messages(messages, failures)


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
            text_kind=engine_message_kind(
                conversation.title_kind, position, message.role, message.text
            ),
        )
        for position, message in enumerate(messages, start=1)
    ]
