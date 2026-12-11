"""Which page a run owns, and which run's page is the newest one (task 138).

Pure bookkeeping: it holds page objects it never touches, so the tab
lifecycle is unit-tested without Chromium. Every run gets one page; a run
can only look its own page up by its own id. Closing or replacing a page
bumps that run's generation, which resets its view diff base; a run's first
page does not, so the view issued on it stays valid.
"""

from collections.abc import Callable
from contextlib import suppress


class RunPages[P]:
    """One page per run id, plus the most recently used live one."""

    def __init__(self, is_closed: Callable[[P], bool]) -> None:
        self._is_closed = is_closed
        self._pages: dict[str, P] = {}
        self._generations: dict[str, int] = {}
        self._order: list[str] = []

    def get(self, run_id: str) -> P | None:
        """The run's own page, or ``None`` when it has none that still lives."""
        page = self._pages.get(run_id)
        if page is None or self._is_closed(page):
            return None
        return page

    def has(self, run_id: str) -> bool:
        return self.get(run_id) is not None

    def record(self, run_id: str, page: P) -> None:
        """Give ``run_id`` its own page; replacing an older one is a new generation."""
        if run_id in self._pages:
            self._bump(run_id)
        self._pages[run_id] = page
        self.touch(run_id)

    def touch(self, run_id: str) -> None:
        """Make this run the newest one; the live view follows it by default."""
        if run_id not in self._pages:
            return
        with suppress(ValueError):
            self._order.remove(run_id)
        self._order.append(run_id)

    def close(self, run_id: str) -> P | None:
        """Forget the run's page and return it so the caller can close it."""
        page = self._pages.pop(run_id, None)
        with suppress(ValueError):
            self._order.remove(run_id)
        if page is not None:
            self._bump(run_id)
        return page

    def active(self) -> str | None:
        """The newest run that still has a live page, or ``None``."""
        for run_id in reversed(self._order):
            if self.has(run_id):
                return run_id
        return None

    def runs(self) -> tuple[str, ...]:
        """The runs with a live page, oldest first."""
        return tuple(run_id for run_id in self._order if self.has(run_id))

    def generation(self, run_id: str) -> int:
        """How often this run's page was created or closed."""
        return self._generations.get(run_id, 0)

    def clear(self) -> tuple[P, ...]:
        """Forget every page and return them, for the caller to close."""
        pages = tuple(self._pages.values())
        for run_id in tuple(self._pages):
            self._bump(run_id)
        self._pages.clear()
        self._order.clear()
        return pages

    def _bump(self, run_id: str) -> None:
        self._generations[run_id] = self.generation(run_id) + 1
