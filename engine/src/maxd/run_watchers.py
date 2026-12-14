"""Who is reading a run's event stream right now, so a push skips them.

A chat reply only needs a push when no device saw it arrive. The event
stream is the proof: a device that held the run's stream when it ended
receives the terminal event, and with it the finished reply, so the push
would repeat what its screen already shows. The registry lives in this
process, where both the stream route and the notifier reach it.
"""

from collections import deque
from collections.abc import Generator
from contextlib import contextmanager, suppress

#: How many delivered run ends are remembered. A run's push is decided in
#: its own finalization, within a moment of the stream's end, so a short
#: memory covers it without growing for the life of the daemon.
REMEMBERED_ENDS = 64


class RunWatchers:
    """The devices holding each run's stream, and the runs whose end they read."""

    def __init__(self) -> None:
        self._attached: dict[str, int] = {}
        self._delivered: deque[str] = deque(maxlen=REMEMBERED_ENDS)

    @contextmanager
    def watching(self, run_id: str) -> Generator[None]:
        """Count this reader for as long as its stream is open."""
        self._attached[run_id] = self._attached.get(run_id, 0) + 1
        try:
            yield
        finally:
            remaining = self._attached[run_id] - 1
            if remaining:
                self._attached[run_id] = remaining
            else:
                del self._attached[run_id]

    def delivered(self, run_id: str) -> None:
        """A device received this run's terminal event and has its reply."""
        self._delivered.append(run_id)

    def claim_unwatched(self, run_id: str) -> bool:
        """True when no device reads this run or has read its end.

        The claim forgets the run: a caller sends at most one push for it,
        so a later claim finds nothing remembered.
        """
        watched = run_id in self._attached or run_id in self._delivered
        with suppress(ValueError):
            self._delivered.remove(run_id)
        return not watched
