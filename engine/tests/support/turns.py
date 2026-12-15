"""Read provider turns as the owner wrote them.

A chat or scheduled run puts a ``[Current time: HH:MM]`` line before its
latest user turn, and a scheduled run adds the firing frame under it;
fake providers that branch on the owner's text strip both.
"""

import re

from maxd.agent.firing_frames import SCHEDULED_FIRING_FRAME
from maxd.providers.base import ChatMessage

_TIME_LINE = re.compile(r"\A\[Current time: \d\d:\d\d\]\n")
_FRAME_LINE = re.compile(r"\A" + re.escape(SCHEDULED_FIRING_FRAME) + r"\n")


def owner_text(message: ChatMessage) -> str:
    """The turn's text without the lines the run added before it."""
    return _FRAME_LINE.sub("", _TIME_LINE.sub("", message.text, count=1), count=1)


def owner_turns(messages: list[ChatMessage]) -> list[ChatMessage]:
    """``messages`` with the run's own lines taken off every turn."""
    return [ChatMessage(message.role, owner_text(message)) for message in messages]
