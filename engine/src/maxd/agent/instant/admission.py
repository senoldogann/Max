"""Who may run an instant command without a model turn (task 691).

Decided once, in the chat queue's owner-chat branch, from the run's
own message: only what the owner typed in the composer or dictated
into it, with nothing else attached to the turn, may skip the model.
Everything Max or another surface wrote, and a message with no
``source`` at all, reaches the normal provider.
"""

from dataclasses import dataclass
from typing import Literal

from maxd.agent.instant.grammar import InstantIntent, match

#: Where a sent message came from, as the app declares it on the send.
type MessageSource = Literal["composer", "dictation", "voice", "intent", "share"]


@dataclass(frozen=True, slots=True)
class InstantFacts:
    """The facts admission judges, read from the run's own message."""

    text: str | None
    source: MessageSource | None
    origin: str | None
    scheduled: bool
    resume_note: str | None
    reply_to: bool
    skill: bool
    attachments: bool
    steered: bool
    provider: str
    tool_access: bool


def instant_intent(facts: InstantFacts) -> InstantIntent | None:
    """The instant command this turn may run, or ``None`` for the model."""
    if (
        facts.text is None
        or facts.source not in ("composer", "dictation")
        or facts.origin is not None
        or facts.scheduled
        or facts.resume_note is not None
        or facts.reply_to
        or facts.skill
        or facts.attachments
        or facts.steered
        or facts.provider != "claude-subscription"
        or not facts.tool_access
    ):
        return None
    return match(facts.text)
