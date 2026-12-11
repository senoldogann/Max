"""Read provider turns as the owner wrote them.

A chat or scheduled run puts a ``[Current time: HH:MM]`` line before its
latest user turn; fake providers that branch on the owner's text strip it.
"""

import re

from maxd.providers.base import ChatMessage

_TIME_LINE = re.compile(r"\A\[Current time: \d\d:\d\d\]\n")


def owner_text(message: ChatMessage) -> str:
    """The turn's text without the current time line the run added."""
    return _TIME_LINE.sub("", message.text, count=1)


def owner_turns(messages: list[ChatMessage]) -> list[ChatMessage]:
    """``messages`` with the current time line taken off every turn."""
    return [ChatMessage(message.role, owner_text(message)) for message in messages]
