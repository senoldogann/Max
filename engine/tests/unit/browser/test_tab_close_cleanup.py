"""Unit tests: an explicit tab close clears the tab's page-scoped state."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import cast

from playwright.async_api import BrowserContext, Page

from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import BrowserConfig

_RUN = "run-a"


class _CDP:
    """One tab's CDP session: records handlers, answers the calls made here."""

    def __init__(self, target: str) -> None:
        self.target = target
        self.handlers: dict[str, list[Callable[[dict[str, object]], None]]] = {}
        self.detached = False

    async def send(self, method: str, params: dict[str, object] | None = None) -> dict[str, object]:
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": f"frame-{self.target}"}}}
        if method == "Page.createIsolatedWorld":
            return {"executionContextId": 7}
        if method == "Target.getTargetInfo":
            return {"targetInfo": {"targetId": self.target}}
        return {}

    def on(self, event: str, handler: Callable[[dict[str, object]], None]) -> None:
        self.handlers.setdefault(event, []).append(handler)

    async def detach(self) -> None:
        self.detached = True

    def fire(self, event: str, payload: dict[str, object]) -> None:
        for handler in list(self.handlers.get(event, ())):
            handler(payload)


class _Browser:
    def is_connected(self) -> bool:
        return True


class _Context:
    def __init__(self) -> None:
        self.browser = _Browser()
        self.pages: list[Page] = []

    async def new_cdp_session(self, page: Page) -> _CDP:
        return cast(_Page, page).cdp


class _Frame:
    parent_frame = None

    def __init__(self, url: str) -> None:
        self.url = url


class _Page:
    def __init__(self, context: _Context, number: int) -> None:
        self.url = f"https://tab-{number}.example/"
        self.context = context
        self.cdp = _CDP(f"target-{number}")
        self.main_frame = _Frame(self.url)
        self.closed = False
        self.listeners: dict[str, list[Callable[..., None]]] = {}

    def is_closed(self) -> bool:
        return self.closed

    async def close(self) -> None:
        self.closed = True

    def on(self, name: str, callback: Callable[..., None]) -> None:
        self.listeners.setdefault(name, []).append(callback)

    def fire(self, name: str, *args: object) -> None:
        for callback in list(self.listeners.get(name, ())):
            callback(*args)


def _session(tmp_path: Path) -> tuple[ChromeSession, _Context]:
    session = ChromeSession(
        BrowserConfig(profile_dir=tmp_path / "profile", runs_dir=tmp_path / "runs")
    )
    context = _Context()
    session._context = cast(BrowserContext, context)  # pyright: ignore[reportPrivateUsage]
    return session, context


async def _open(session: ChromeSession, context: _Context, number: int, first: bool) -> _Page:
    """Record a tab the way ``open_tab`` does, with every watcher attached."""
    page = _Page(context, number)
    tab = cast(Page, page)
    if first:
        session._pages.record(_RUN, tab)  # pyright: ignore[reportPrivateUsage]
    else:
        session._pages.adopt(_RUN, tab)  # pyright: ignore[reportPrivateUsage]
    session._watch(_RUN, tab)  # pyright: ignore[reportPrivateUsage]
    await session._events.track_opens(_RUN, tab)  # pyright: ignore[reportPrivateUsage]
    await session._files.track(_RUN, tab)  # pyright: ignore[reportPrivateUsage]
    # The cursor attach finishes before the tab is used.
    await session._cursor.move(tab, 1.0, 1.0, "click")  # pyright: ignore[reportPrivateUsage]
    # Chrome reports the tab's main frame and its committed document.
    page.cdp.fire(
        "Page.frameNavigated", {"frame": {"id": f"frame-target-{number}", "url": page.url}}
    )
    return page


def test_closing_a_tab_clears_its_cursor_frame_and_page_state(tmp_path: Path) -> None:
    """dot's audit (task 724, finding 3): after 100 explicit close
    cycles there were 0 pages but 100 cursor layers and 100 frame
    references left. ``close_tab`` dropped the page and closed it,
    but never forgot the cursor layer, the served-address frame, the
    numbering slot or the other page-scoped watchers."""

    async def run() -> None:
        session, context = _session(tmp_path)
        first = await _open(session, context, 1, first=True)
        for number in range(2, 12):
            page = await _open(session, context, number, first=False)
            await session.close_tab(_RUN, number, page.url)
            assert page.closed
        cursor = session._cursor  # pyright: ignore[reportPrivateUsage]
        served = session._events._served  # pyright: ignore[reportPrivateUsage]
        assert list(cursor._layers) == [cast(Page, first)]  # pyright: ignore[reportPrivateUsage]
        assert list(served._main_frame) == [cast(Page, first)]  # pyright: ignore[reportPrivateUsage]
        numbered = session._pages._numbered[_RUN]  # pyright: ignore[reportPrivateUsage]
        assert [page for page in numbered if page is not None] == [cast(Page, first)]
        # The numbers of later tabs do not shift when one closes.
        assert session._pages.tabs(_RUN) == ((1, cast(Page, first)),)  # pyright: ignore[reportPrivateUsage]
        watching = session._files._watching[_RUN]  # pyright: ignore[reportPrivateUsage]
        assert watching == {cast(Page, first)}
        assert session._records._watching[_RUN] == {cast(Page, first)}  # pyright: ignore[reportPrivateUsage]
        sessions = session._events._open_sessions  # pyright: ignore[reportPrivateUsage]
        assert list(sessions) == [cast(Page, first)]
        track_sessions = session._files._track_sessions  # pyright: ignore[reportPrivateUsage]
        assert list(track_sessions) == [cast(Page, first)]

    asyncio.run(run())


def test_a_late_callback_of_a_closed_tab_changes_nothing(tmp_path: Path) -> None:
    """dot's audit (task 724, finding 3): callbacks that arrive after
    an explicit close must not recreate the tab's frame state or
    leave a notice for a tab the run no longer owns."""

    async def run() -> None:
        session, context = _session(tmp_path)
        await _open(session, context, 1, first=True)
        page = await _open(session, context, 2, first=False)
        await session.close_tab(_RUN, 2, page.url)
        served = session._events._served  # pyright: ignore[reportPrivateUsage]
        # Playwright's and Chrome's late reports of a move on the dead tab.
        page.fire("framenavigated", page.main_frame)
        page.cdp.fire("Page.frameNavigated", {"frame": {"id": "frame-target-2", "url": page.url}})
        page.cdp.fire(
            "Page.navigatedWithinDocument", {"frameId": "frame-target-2", "url": page.url}
        )
        tab = cast(Page, page)
        assert tab not in served._main_frame  # pyright: ignore[reportPrivateUsage]
        assert tab not in served._unsettled  # pyright: ignore[reportPrivateUsage]
        assert session.notices(_RUN) == ()

    asyncio.run(run())
