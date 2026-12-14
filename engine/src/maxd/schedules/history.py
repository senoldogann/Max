"""Bounded history for a scheduled run in its home chat (task 566).

A recurring schedule appends to one chat forever, so its provider
history cannot grow with the chat: a scheduled run sees the last
``SCHEDULED_TURNS_KEPT`` scheduled turns (its own included) and the
owner messages between them. Owner chats are unchanged: an owner run
still sees its whole chat. The firing frame marks only the newest
turn and is never stored, so bounding must end at the current run's
turn, which the caller guarantees.
"""

from collections.abc import Sequence
from dataclasses import dataclass

#: Scheduled turns a scheduled run's history keeps, its own included.
SCHEDULED_TURNS_KEPT = 5


@dataclass(frozen=True, slots=True)
class HistoryTurn:
    """One stored turn, as history bounding reads it."""

    role: str
    text: str
    #: A scheduled run's user turn (``messages.kind``), not an owner's.
    scheduled: bool


def bounded_scheduled_history(turns: Sequence[HistoryTurn]) -> list[HistoryTurn]:
    """The turns a scheduled run sees, oldest first.

    With at most ``SCHEDULED_TURNS_KEPT`` scheduled turns the whole
    history stands, including owner messages from before the first
    scheduled turn (a one-off homed in the owner's chat sees that
    chat's context). Past that, the window opens at the oldest kept
    scheduled turn: older scheduled turns, their replies and the
    owner messages before the window drop, while owner messages
    between the kept turns stay.
    """
    scheduled = [
        index for index, turn in enumerate(turns) if turn.scheduled and turn.role == "user"
    ]
    if len(scheduled) <= SCHEDULED_TURNS_KEPT:
        return list(turns)
    return list(turns[scheduled[-SCHEDULED_TURNS_KEPT] :])
