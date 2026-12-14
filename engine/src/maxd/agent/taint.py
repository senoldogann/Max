"""The seam where a tool reports that untrusted text entered the conversation.

Conversation taint (tasks 319 and 358, docs/architecture/hands.md) is not on
main yet. Every source calls :func:`note_untrusted_read` today so the task
that lands taint only fills this one function: it marks the run's
conversation tainted, and the gate reads it. Until then the gate treats
every chat as tainted wherever a rule depends on it (``messages_send``
always asks), which is the safe reading of an unknown.
"""

from typing import Literal

from maxd.agent.run_context import RunContext

#: The tools that bring other people's words into a chat through this seam.
type TaintSource = Literal["messages_read", "one_time_code"]


def note_untrusted_read(run: RunContext, source: TaintSource) -> None:
    """Record that ``source`` put untrusted text into ``run``'s conversation.

    A no-op until conversation taint lands; see the module docstring.
    """
    del run, source


def conversation_tainted(run: RunContext) -> bool:
    """Whether ``run``'s conversation holds untrusted text.

    Always true until conversation taint lands, so a rule gated on taint
    applies everywhere rather than nowhere.
    """
    del run
    return True
