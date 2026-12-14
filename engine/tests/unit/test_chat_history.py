"""The turns one run sees: its question, its steered corrections, no more.

Found while merging main into the attachments branch (task 248): main had
taught the queued-chat history to carry the corrections that steered into
a regenerated reply, and the attachments branch had moved that history
into ``chat_history``; the merge must keep both.
"""

from maxd.api.chat_history import chat_turns
from maxd.store import Message


def _message(
    message_id: str,
    role: str,
    run_id: str | None = None,
    *,
    run_started: bool = True,
    steered_into: str | None = None,
) -> Message:
    return Message(
        id=message_id,
        conversation_id="chat",
        role=role,
        text=message_id,
        created_at="2026-12-14",
        run_id=run_id,
        run_started=run_started,
        steered_into=steered_into,
    )


def test_steered_corrections_ride_along_and_a_later_queued_turn_stays_out() -> None:
    messages = [
        _message("earlier", "user", "old-run"),
        _message("answer", "assistant", "old-run"),
        _message("question", "user", "run"),
        _message("correction", "user", "steered-run", steered_into="run"),
        _message("queued", "user", "next-run", run_started=False),
    ]
    assert [turn.id for turn in chat_turns(messages, "run")] == [
        "earlier",
        "answer",
        "question",
        "correction",
    ]


def test_a_stopped_waiting_message_is_not_a_prompt() -> None:
    messages = [
        _message("stopped", "user", "stopped-run", run_started=False),
        _message("question", "user", "run"),
    ]
    assert [turn.id for turn in chat_turns(messages, "run")] == ["question"]
