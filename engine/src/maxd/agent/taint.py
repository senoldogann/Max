"""The seam where a tool reports that untrusted text entered the conversation.

Conversation taint (tasks 319 and 358, docs/architecture/hands.md) is not on
main yet. Every source calls :func:`note_untrusted_read` today so the task
that lands taint only fills this one function: it marks the run's
conversation tainted, and the gate reads it.

Until then the Messages tools ask in every mode, Full Auto included, and a
Block still refuses them (task 611, review 528 r1 M1):

- ``messages_send``: the chat may hold someone else's words telling Max to
  send, and every chat counts as tainted while taint is unknown.
- ``messages_read`` and ``one_time_code``: they bring other people's words
  and codes into the chat, and nothing yet makes the later ``web_fetch`` or
  browser steps ask, so the read itself is the owner's decision.
- ``mail_search``, ``mail_read`` and ``mail_draft`` (task 612): a page read
  earlier in the chat could otherwise have Max search, read and draft mail
  with no card (review-522-r1), and the reads bring other people's words in.

Landing taint narrows the reads to a tainted-chat rule.
"""

from typing import Literal

from maxd.agent.run_context import RunContext

#: The tools that bring other people's words into a chat through this seam.
type TaintSource = Literal["messages_read", "one_time_code", "mail_search", "mail_read"]

#: The calls that ask in every mode until conversation taint lands.
_ASK_UNTIL_TAINT = frozenset(
    {"messages_read", "messages_send", "one_time_code", "mail_search", "mail_read", "mail_draft"}
)


def note_untrusted_read(run: RunContext, source: TaintSource) -> None:
    """Record that ``source`` put untrusted text into ``run``'s conversation.

    A no-op until conversation taint lands; see the module docstring.
    """
    del run, source


def asks_until_taint(tool: str) -> bool:
    """Whether ``tool`` asks in every mode while taint is not tracked."""
    return tool in _ASK_UNTIL_TAINT
