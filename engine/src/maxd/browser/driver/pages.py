"""Which pages a run owns, and which run's page is the newest one (tasks 138, 203).

Pure bookkeeping: it holds page objects it never touches, so the tab
lifecycle is unit-tested without Chromium. A run acts on one page, its
current tab, and can only look its own pages up by its own id. A tab the
run's own action opened (a ``target=_blank`` link, ``window.open``) is
adopted: it becomes the current tab, and the tab that opened it stays
underneath until the run ends, so the run falls back to it when the new
tab closes itself. A tab a page opened by itself is kept in the background
and closed with the run. Changing the current tab bumps that run's
generation, which resets its view diff base; a run's first page does not,
so the view issued on it stays valid.
"""

from collections.abc import Callable
from contextlib import suppress


class RunPages[P]:
    """The pages of each run, plus the most recently used live one."""

    def __init__(self, is_closed: Callable[[P], bool]) -> None:
        self._is_closed = is_closed
        # Each run's tabs, oldest first; the last one is the current tab.
        self._pages: dict[str, list[P]] = {}
        self._background: dict[str, list[P]] = {}
        self._generations: dict[str, int] = {}
        self._order: list[str] = []
        # Each run's tabs in the order they opened: a tab's number is its
        # place here plus one, stable while the run lives (task 615). A
        # tab that is gone leaves an empty slot, not its page: the number
        # stays taken, the reference does not (task 724, finding 3).
        self._numbered: dict[str, list[P | None]] = {}

    def get(self, run_id: str) -> P | None:
        """The run's current tab, or ``None`` when it has none that still lives."""
        stack = self._pages.get(run_id)
        if not stack or self._is_closed(stack[-1]):
            return None
        return stack[-1]

    def has(self, run_id: str) -> bool:
        return self.get(run_id) is not None

    def owns(self, run_id: str, page: P) -> bool:
        """Whether ``page`` is one of the run's tabs, current or not."""
        pages = (*self._pages.get(run_id, ()), *self._background.get(run_id, ()))
        return any(item is page for item in pages)

    def record(self, run_id: str, page: P) -> None:
        """Give ``run_id`` its own page; replacing an older one is a new generation."""
        if run_id in self._pages:
            self._bump(run_id)
        self._pages[run_id] = [page]
        self._numbered[run_id] = [page]
        self.touch(run_id)

    def adopt(self, run_id: str, page: P) -> None:
        """Make a tab the run's action opened its current tab; the opener stays."""
        stack = self._pages.get(run_id)
        if stack is None:
            self.record(run_id, page)
            return
        stack.append(page)
        self._number(run_id, page)
        self._bump(run_id)
        self.touch(run_id)

    def keep(self, run_id: str, page: P) -> None:
        """Hold a tab a page opened by itself until the run ends, without acting on it."""
        self._background.setdefault(run_id, []).append(page)
        self._number(run_id, page)

    def _number(self, run_id: str, page: P) -> None:
        numbered = self._numbered.setdefault(run_id, [])
        if all(item is not page for item in numbered):
            numbered.append(page)

    def tabs(self, run_id: str) -> tuple[tuple[int, P], ...]:
        """The run's open tabs with their numbers, in the order they opened."""
        numbered = self._numbered.get(run_id, [])
        listed: list[tuple[int, P]] = []
        for number, page in enumerate(numbered, start=1):
            if page is None:
                continue
            if self.owns(run_id, page) and not self._is_closed(page):
                listed.append((number, page))
            else:
                # Gone on its own or dropped: keep the number, drop the page.
                numbered[number - 1] = None
        return tuple(listed)

    def select(self, run_id: str, page: P) -> bool:
        """Make one of the run's own tabs its current tab; another run's never.

        A change of the current tab is a new generation; selecting the
        current tab again changes nothing.
        """
        stack = self._pages.get(run_id)
        if stack is None or not self.owns(run_id, page):
            return False
        if stack and stack[-1] is page:
            return True
        self._remove(run_id, page)
        stack.append(page)
        self._bump(run_id)
        self.touch(run_id)
        return True

    def drop(self, run_id: str, page: P) -> bool:
        """Forget one of the run's tabs for the caller to close; closing the
        current tab makes the one under it current, a new generation."""
        stack = self._pages.get(run_id)
        if stack is None or not self.owns(run_id, page):
            return False
        current = stack[-1] if stack else None
        self._remove(run_id, page)
        self._unnumber(run_id, page)
        if current is page:
            self._bump(run_id)
        return True

    def _unnumber(self, run_id: str, page: P) -> None:
        numbered = self._numbered.get(run_id, [])
        for index, item in enumerate(numbered):
            if item is page:
                numbered[index] = None

    def _remove(self, run_id: str, page: P) -> None:
        for pages in (self._pages.get(run_id), self._background.get(run_id)):
            if pages is not None:
                pages[:] = [item for item in pages if item is not page]

    def fall_back(self, run_id: str) -> P | None:
        """Drop closed tabs from the top; the live tab under them becomes current.

        Returns that tab, a new generation, or ``None`` when no tab is left
        that lives (the run's pages stay for ``close`` to return).
        """
        stack = self._pages.get(run_id)
        if not stack or not self._is_closed(stack[-1]):
            return None
        live = [page for page in stack if not self._is_closed(page)]
        if not live:
            return None
        for page in stack:
            if all(page is not item for item in live):
                self._unnumber(run_id, page)
        stack[:] = live
        self._bump(run_id)
        self.touch(run_id)
        return live[-1]

    def touch(self, run_id: str) -> None:
        """Make this run the newest one; the live view follows it by default."""
        if run_id not in self._pages:
            return
        with suppress(ValueError):
            self._order.remove(run_id)
        self._order.append(run_id)

    def close(self, run_id: str) -> tuple[P, ...]:
        """Forget the run's pages and return them so the caller can close them."""
        stack = self._pages.pop(run_id, [])
        background = self._background.pop(run_id, [])
        self._numbered.pop(run_id, None)
        with suppress(ValueError):
            self._order.remove(run_id)
        if stack:
            self._bump(run_id)
        return (*stack, *background)

    def active(self) -> str | None:
        """The newest run that still has a live page, or ``None``."""
        for run_id in reversed(self._order):
            if self.has(run_id):
                return run_id
        return None

    def all_pages(self) -> tuple[P, ...]:
        """Every run's tabs, current, underneath and background, each once."""
        pages = [page for stack in self._pages.values() for page in stack]
        pages += [page for stack in self._background.values() for page in stack]
        return tuple(dict.fromkeys(pages))

    def runs(self) -> tuple[str, ...]:
        """The runs with a live page, oldest first."""
        return tuple(run_id for run_id in self._order if self.has(run_id))

    def generation(self, run_id: str) -> int:
        """How often this run's current tab was created, changed or closed."""
        return self._generations.get(run_id, 0)

    def clear(self) -> tuple[P, ...]:
        """Forget every page and return them, for the caller to close."""
        pages = tuple(page for stack in self._pages.values() for page in stack)
        background = tuple(page for stack in self._background.values() for page in stack)
        for run_id in tuple(self._pages):
            self._bump(run_id)
        self._pages.clear()
        self._background.clear()
        self._numbered.clear()
        self._order.clear()
        return (*pages, *background)

    def _bump(self, run_id: str) -> None:
        self._generations[run_id] = self.generation(run_id) + 1
