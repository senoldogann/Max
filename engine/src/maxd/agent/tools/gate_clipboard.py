"""Clipboard write liveness for the approval gate (task 631).

Split from :mod:`maxd.agent.tools.approval_gate` (the 400-line limit):
a tainted chat's clipboard write must stay tainted while the approval
card waits, so a trust change refuses the write.
"""

from collections.abc import Callable


def clipboard_write_live(
    live: Callable[[], bool], is_tainted: Callable[[], bool], tainted: bool
) -> Callable[[], bool]:
    """A liveness check that also requires the chat's taint to be what it was at the check."""

    def check() -> bool:
        return live() and is_tainted() == tainted

    return check
