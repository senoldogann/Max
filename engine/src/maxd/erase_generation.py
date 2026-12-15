"""How many owner erases this process has run, for writers already in flight.

A writer that read the owner's data before an erase must not write it back
after: the ideas job builds its input from MEMORY.md and the goals, then
waits on the provider; a run's memory edit reads MEMORY.md, then waits on
the gate. Each one notes the generation when it reads and checks it again
under the lock it writes with; the erase advances it while it holds those
locks (``docs/privacy.md``, review-386 finding 5).

It is process-wide, like the memory write lock, because the memory tools are
built outside the app's parts and must see the same count.
"""

import threading


class EraseGeneration:
    """A counter the erase advances; readers compare, never reset it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0

    def current(self) -> int:
        with self._lock:
            return self._value

    def advance(self) -> int:
        with self._lock:
            self._value += 1
            return self._value

    def moved_since(self, seen: int | None) -> bool:
        """True when an erase ran since ``seen``; ``None`` never moved."""
        return seen is not None and self.current() != seen


ERASE_GENERATION = EraseGeneration()
