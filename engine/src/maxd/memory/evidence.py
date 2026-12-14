"""When an owner said something: a quote's evidence time and a lift.

A quote's evidence is the time of the newest owner message carrying it,
never the chat's latest message: an old quote re-sent by the model after
a forget lifts nothing. A lift also needs the quote to spell out the
re-added text itself (task 543 review, round 2): any later owner
sentence is not consent to bring a forgotten fact back.
"""

from datetime import datetime

from maxd.memory.entries import OwnerMessage
from maxd.memory.entry_content import quote_carries


def quote_time(quote: str | None, owner_messages: tuple[OwnerMessage, ...]) -> datetime | None:
    """When the newest owner message carrying ``quote`` was sent, or None."""
    if not quote:
        return None
    collapsed = " ".join(quote.split())
    if not 8 <= len(collapsed) <= 280:
        return None
    times = [sent for message, sent in owner_messages if collapsed in " ".join(message.split())]
    return max(times) if times else None


def lift_time(
    quote: str | None, text: str | None, owner_messages: tuple[OwnerMessage, ...]
) -> datetime | None:
    """The evidence time a quote lifts a forget with, or None.

    None unless the quote is verbatim from the owner and carries ``text``
    (folded as the tombstone's text hash folds); when unsure, the forget
    stays.
    """
    if not text or not quote_carries(quote, text):
        return None
    return quote_time(quote, owner_messages)
