"""Which attachments a run resends: the latest turn, then earlier ones newest first.

The CLI keeps no session, so every run rebuilds the conversation and resends
the files it talks about. That costs tokens on every turn, and it is what
makes a follow-up question about an earlier image work. The per-run budget
bounds the cost: the current turn's files always go, earlier ones go while
they fit, and the rest become a stub naming the file
(docs/composer-attachments.md, "Earlier turns").
"""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BudgetItem:
    """One stored attachment's id and byte size, as the budget counts it."""

    attachment_id: str
    byte_size: int


def plan_resend(
    messages: Sequence[Sequence[BudgetItem]], latest: int, budget: int
) -> frozenset[str]:
    """The ids this run sends as content, in a history ordered oldest first.

    ``latest`` indexes the message the run answers; its attachments are
    always included, because the run exists for them. Earlier messages are
    walked newest first and included while the budget allows, so a follow-up
    question about the most recent image still finds its pixels.
    """
    if not messages:
        raise ValueError("A run's history has no message.")
    if not 0 <= latest < len(messages):
        raise ValueError("The latest message is not in the history.")
    included = {item.attachment_id for item in messages[latest]}
    used = sum(item.byte_size for item in messages[latest])
    for message in reversed(messages[:latest]):
        for item in message:
            if used + item.byte_size > budget:
                continue
            used += item.byte_size
            included.add(item.attachment_id)
    return frozenset(included)
