"""The one hook a tool calls before untrusted web content reaches the model (task 351).

A tool that hands the model text a stranger wrote (search results today)
awaits :class:`UntrustedContentHook` first, after the content is read and
before the result is returned. Conversation taint (tasks 319 and 358, PR
#312) plugs in here: its mark is set by the time the model can read the
text, so the mark is a guarantee and not a matter of stream timing. If the
hook raises, the tool withholds the result instead of returning it unmarked.

The daemon wires :func:`maxd.agent.tools.taint.untrusted_mark`; a test or a
registry without a stored run passes :func:`ignore_untrusted_content`.
"""

from typing import Protocol

from maxd.agent.run_context import RunContext


class UntrustedContentHook(Protocol):
    async def __call__(self, run: RunContext, tool: str) -> None:
        """Mark ``run``'s conversation as having read content from ``tool``."""
        ...


async def ignore_untrusted_content(run: RunContext, tool: str) -> None:
    """A hook that marks nothing, for a registry no stored run uses."""
    del run, tool
