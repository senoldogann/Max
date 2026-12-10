"""Which message carries the failure of the run that never replied."""

from maxd.api.messages import RunFailure, failures_for_messages
from maxd.api.responses import MessageFailureOut
from maxd.providers.base import ErrorCode
from maxd.store.conversations import Message

EARLY = "2026-12-10T10:00:00+00:00"
LATER = "2026-12-10T10:00:01+00:00"
LATEST = "2026-12-10T10:00:02+00:00"


def _message(message_id: str, role: str, created_at: str) -> Message:
    return Message(
        id=message_id,
        conversation_id="conversation",
        role=role,
        text=f"{role} text",
        created_at=created_at,
    )


def _failure(started_at: str, code: ErrorCode, message: str) -> RunFailure:
    return RunFailure(started_at=started_at, code=code, message=message)


def test_a_failed_run_without_a_reply_marks_the_message_that_started_it() -> None:
    messages = [_message("m1", "user", EARLY)]

    failures = failures_for_messages(messages, [_failure(LATER, "interrupted", "stopped")])

    assert failures == {"m1": MessageFailureOut(code="interrupted", message="stopped")}


def test_a_stored_reply_keeps_the_message_clean() -> None:
    messages = [_message("m1", "user", EARLY), _message("m2", "assistant", LATER)]

    assert failures_for_messages(messages, [_failure(LATER, "interrupted", "stopped")]) == {}


def test_each_failure_stays_on_its_own_message() -> None:
    messages = [
        _message("m1", "user", EARLY),
        _message("m2", "user", LATER),
        _message("m3", "assistant", LATEST),
    ]
    failures = [
        _failure(EARLY, "quota", "limit used up"),
        _failure(LATER, "interrupted", "stopped"),
    ]

    assert failures_for_messages(messages, failures) == {
        "m1": MessageFailureOut(code="quota", message="limit used up")
    }


def test_a_run_that_started_before_the_message_is_ignored() -> None:
    messages = [_message("m1", "user", LATER)]

    assert failures_for_messages(messages, [_failure(EARLY, "quota", "limit used up")]) == {}


def test_a_missing_reply_and_a_failure_are_both_required() -> None:
    messages = [_message("m1", "user", EARLY), _message("m2", "user", LATER)]

    assert failures_for_messages(messages, []) == {}
