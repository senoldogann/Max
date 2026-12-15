"""Unit tests: a run's tabs by number, switched and closed only by that run (task 615)."""

from maxd.browser.driver.pages import RunPages
from maxd.browser.driver.run_tabs import history_target


class _Page:
    def __init__(self) -> None:
        self.closed = False


def _pages() -> RunPages[_Page]:
    return RunPages(lambda page: page.closed)


def test_tabs_are_numbered_in_the_order_they_opened() -> None:
    pages = _pages()
    first, adopted, popup = _Page(), _Page(), _Page()
    pages.record("run-a", first)
    pages.adopt("run-a", adopted)
    pages.keep("run-a", popup)
    assert pages.tabs("run-a") == ((1, first), (2, adopted), (3, popup))
    adopted.closed = True
    # A closed tab drops out; the others keep their numbers.
    assert pages.tabs("run-a") == ((1, first), (3, popup))
    assert pages.tabs("run-b") == ()


def test_selecting_a_tab_makes_it_current_and_is_a_new_generation() -> None:
    pages = _pages()
    first, second, popup = _Page(), _Page(), _Page()
    pages.record("run-a", first)
    pages.adopt("run-a", second)
    pages.keep("run-a", popup)
    generation = pages.generation("run-a")
    assert pages.select("run-a", first)
    assert pages.get("run-a") is first
    assert pages.generation("run-a") == generation + 1
    # Selecting the current tab again changes nothing.
    assert pages.select("run-a", first)
    assert pages.generation("run-a") == generation + 1
    # A page the run's page opened by itself can become current too.
    assert pages.select("run-a", popup)
    assert pages.get("run-a") is popup
    assert pages.tabs("run-a") == ((1, first), (2, second), (3, popup))


def test_a_run_never_selects_or_drops_another_runs_tab() -> None:
    pages = _pages()
    mine, theirs = _Page(), _Page()
    pages.record("run-a", mine)
    pages.record("run-b", theirs)
    assert not pages.select("run-a", theirs)
    assert not pages.drop("run-a", theirs)
    assert pages.get("run-b") is theirs
    assert pages.get("run-a") is mine


def test_dropping_the_current_tab_falls_back_to_the_one_under_it() -> None:
    pages = _pages()
    first, second = _Page(), _Page()
    pages.record("run-a", first)
    pages.adopt("run-a", second)
    generation = pages.generation("run-a")
    assert pages.drop("run-a", second)
    assert pages.get("run-a") is first
    assert pages.generation("run-a") == generation + 1
    assert pages.tabs("run-a") == ((1, first),)
    # Dropping a tab that is not current keeps the generation.
    third = _Page()
    pages.adopt("run-a", third)
    generation = pages.generation("run-a")
    assert pages.drop("run-a", first)
    assert pages.generation("run-a") == generation
    assert pages.close("run-a") == (third,)
    assert pages.tabs("run-a") == ()


def test_the_history_target_is_one_entry_away_or_none() -> None:
    urls = ("about:blank", "https://a.example/", "https://b.example/")
    assert history_target(urls, 2, -1) == "https://a.example/"
    assert history_target(urls, 1, 1) == "https://b.example/"
    assert history_target(urls, 2, 1) is None
    assert history_target(urls, 0, -1) is None
