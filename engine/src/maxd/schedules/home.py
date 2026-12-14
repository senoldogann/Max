"""Which chat a schedule runs in: its home chat (task 566).

A one-off an owner run creates in chat X runs in X, so a reminder set
in a chat fires in that chat. Everything else gets a dedicated chat
created with the schedule: recurring schedules, schedules created
from Settings or an idea, and schedules another scheduled run
creates. Engine jobs (memory tidy, ideas) never become a home: their
runs carry no schedule id, but their conversation kind is ``engine``,
not ``chat``, so the kind check below keeps them out.
"""

from maxd.schedules.models import ScheduleKind
from maxd.store.conversation_text import short_line

#: How much of the prompt names a dedicated home chat. Schedules have
#: no name field, so the title is the prompt's short line, the same
#: length the conversation list derives a display title at.
HOME_TITLE_LIMIT = 60


def home_chat_id(
    kind: ScheduleKind, calling_chat_id: str | None, calling_kind: str | None
) -> str | None:
    """The existing chat a new schedule homes in, or None for a dedicated one.

    ``calling_chat_id`` is the chat the creating run runs in, or None
    when there is no creating run (Settings, an idea) or the creating
    run is itself scheduled; the caller resolves that, because only it
    knows the run. ``calling_kind`` is that chat's stored kind, read
    inside the create transaction, or None when the chat is gone.
    """
    if kind == "once" and calling_chat_id is not None and calling_kind == "chat":
        return calling_chat_id
    return None


def dedicated_home_title(prompt: str) -> str:
    """The title a dedicated home chat is created with: the prompt, shortened."""
    return short_line(prompt, HOME_TITLE_LIMIT)
