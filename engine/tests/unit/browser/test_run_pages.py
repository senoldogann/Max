"""Unit tests: one page per run, the newest live one, and generations (task 138)."""

from maxd.browser.driver.pages import RunPages


class _Page:
    def __init__(self, closed: bool) -> None:
        self.closed = closed


def _is_closed(page: _Page) -> bool:
    return page.closed


def _pages() -> tuple[RunPages[_Page], list[_Page]]:
    pages: RunPages[_Page] = RunPages(_is_closed)
    return pages, []


def test_each_run_gets_only_its_own_page() -> None:
    pages, _ = _pages()
    first, second = _Page(False), _Page(False)
    pages.record("run-a", first)
    pages.record("run-b", second)
    assert pages.get("run-a") is first
    assert pages.get("run-b") is second
    assert pages.get("run-c") is None


def test_active_is_the_newest_live_page_and_falls_back_on_close() -> None:
    pages, _ = _pages()
    first, second = _Page(False), _Page(False)
    pages.record("run-a", first)
    pages.record("run-b", second)
    assert pages.active() == "run-b"
    pages.touch("run-a")
    assert pages.active() == "run-a"
    assert pages.close("run-a") == (first,)
    assert pages.active() == "run-b"
    assert pages.close("run-b") == (second,)
    assert pages.active() is None


def test_a_closed_page_is_replaced_with_a_new_generation() -> None:
    pages, _ = _pages()
    pages.record("run-a", _Page(False))
    first_generation = pages.generation("run-a")
    # A run's first page keeps the view issued on it valid.
    assert first_generation == 0
    assert pages.generation("run-b") == 0

    # The page died under the run: it no longer belongs to the run.
    dead = _Page(True)
    pages.record("run-b", dead)
    assert pages.get("run-b") is None
    assert pages.has("run-b") is False

    pages.record("run-a", _Page(False))
    assert pages.generation("run-a") > first_generation
    assert pages.close("run-a") != ()
    assert pages.generation("run-a") > first_generation + 1


def test_clear_returns_every_page_and_forgets_the_runs() -> None:
    pages, _ = _pages()
    first, second = _Page(False), _Page(False)
    pages.record("run-a", first)
    pages.record("run-b", second)
    assert pages.clear() == (first, second)
    assert pages.runs() == ()
    assert pages.active() is None
    assert pages.generation("run-a") == 1


def test_a_tab_the_run_opened_becomes_current_and_falls_back_when_it_closes() -> None:
    """Task 203: the opener stays the run's until the run ends."""
    pages, _ = _pages()
    opener, popup = _Page(False), _Page(False)
    pages.record("run-a", opener)
    first_generation = pages.generation("run-a")
    pages.adopt("run-a", popup)
    assert pages.get("run-a") is popup
    assert pages.owns("run-a", opener)
    assert pages.generation("run-a") == first_generation + 1
    # Nothing to fall back from while the popup lives.
    assert pages.fall_back("run-a") is None
    popup.closed = True
    assert pages.get("run-a") is None
    assert pages.fall_back("run-a") is opener
    assert pages.get("run-a") is opener
    assert pages.generation("run-a") == first_generation + 2


def test_a_tab_the_page_opened_by_itself_stays_in_the_background_until_run_end() -> None:
    pages, _ = _pages()
    current, background = _Page(False), _Page(False)
    pages.record("run-a", current)
    pages.keep("run-a", background)
    assert pages.get("run-a") is current
    assert pages.owns("run-a", background)
    assert not pages.owns("run-b", background)
    assert pages.close("run-a") == (current, background)
    assert not pages.owns("run-a", background)


def test_no_live_tab_left_means_no_fall_back() -> None:
    pages, _ = _pages()
    opener, popup = _Page(False), _Page(False)
    pages.record("run-a", opener)
    pages.adopt("run-a", popup)
    opener.closed = True
    popup.closed = True
    assert pages.fall_back("run-a") is None
    assert pages.close("run-a") == (opener, popup)


def test_runs_lists_only_live_pages_oldest_first() -> None:
    pages, _ = _pages()
    pages.record("run-a", _Page(False))
    pages.record("run-b", _Page(True))
    pages.record("run-c", _Page(False))
    assert pages.runs() == ("run-a", "run-c")
