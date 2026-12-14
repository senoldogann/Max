"""Unit tests: the screencast follows one run's page and says idle without one.

Task 138: a client that names a run watches that run's tab; a client that
names none follows the newest run with a page; no page means the idle state,
and a page that appears later is followed without a new watcher.
"""

import asyncio
import base64
from collections.abc import Callable
from typing import cast

import pytest
from playwright.async_api import CDPSession

from maxd.browser.driver import BrowserDriverError, ChromeSession
from maxd.live import BrowserIdle, BrowserLiveHub
from maxd.live import browser as live_browser
from support.waits import HANG_GUARD_SECONDS


class _Cdp:
    def __init__(self, run_id: str | None, page: str) -> None:
        self.run_id = run_id
        self.page = page
        self.commands: list[str] = []
        self.starts: list[tuple[int, int]] = []
        self.detached = False
        self._handlers: dict[str, Callable[[dict[str, object]], None]] = {}

    def on(self, event: str, handler: Callable[[dict[str, object]], None]) -> None:
        assert event in ("Page.screencastFrame", "Page.frameNavigated")
        self._handlers[event] = handler

    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object] | None:
        self.commands.append(method)
        if method == "Page.startScreencast" and params is not None:
            self.starts.append((cast(int, params["maxWidth"]), cast(int, params["maxHeight"])))
        return None

    async def detach(self) -> None:
        self.detached = True

    def emit(self) -> None:
        handler = self._handlers.get("Page.screencastFrame")
        assert handler is not None
        handler(
            {
                "data": base64.b64encode(b"\xff\xd8frame\xff\xd9").decode(),
                "metadata": {"deviceWidth": 640, "deviceHeight": 400},
                "sessionId": 1,
            }
        )


class _Session:
    """The slice of ChromeSession the hub uses, with one page per run."""

    def __init__(self, runs: set[str]) -> None:
        self.runs = runs
        self.requests: list[str | None] = []
        self.cdps: list[_Cdp] = []
        # Each run's current tab, by identity: adopting a popup swaps
        # in a new token while the opener token stays alive underneath.
        self.pages: dict[str, object] = {run_id: object() for run_id in runs}
        self.page_names: dict[int, str] = {id(page): "opener" for page in self.pages.values()}

    def has_page(self, run_id: str) -> bool:
        return run_id in self.runs

    def active_run(self) -> str | None:
        return next(iter(self.runs), None)

    def live_page(self, run_id: str | None) -> object | None:
        target = run_id if run_id is not None else self.active_run()
        if target is None or target not in self.runs:
            return None
        return self.pages.setdefault(target, object())

    def adopt(self, run_id: str) -> None:
        """The run's action opened a popup and it became the current tab."""
        popup = object()
        self.pages[run_id] = popup
        self.page_names[id(popup)] = "popup"

    async def new_cdp_session(self, run_id: str | None) -> CDPSession:
        self.requests.append(run_id)
        target = run_id if run_id is not None else self.active_run()
        if target is None or target not in self.runs:
            raise BrowserDriverError("the browser page is closed or has not started")
        page = self.live_page(target)
        cdp = _Cdp(target, self.page_names.get(id(page), "opener"))
        self.cdps.append(cdp)
        return cast(CDPSession, cdp)


def _hub(session: _Session) -> BrowserLiveHub:
    async def provide() -> ChromeSession:
        return cast(ChromeSession, session)

    return BrowserLiveHub(provide)


def test_unnamed_watch_follows_the_newest_run() -> None:
    async def run() -> None:
        session = _Session({"run-a"})
        hub = _hub(session)
        subscription = await hub.subscribe(640, 400, None)
        assert session.requests == [None]
        session.cdps[0].emit()
        item = await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS)
        assert isinstance(item, bytes)
        await hub.close()
        assert session.cdps[0].detached

    asyncio.run(run())


def test_a_named_watch_moves_capture_to_that_runs_page() -> None:
    async def run() -> None:
        session = _Session({"run-a", "run-b"})
        hub = _hub(session)
        first = await hub.subscribe(640, 400, "run-a")
        assert session.requests == ["run-a"]
        second = await hub.subscribe(640, 400, "run-b")
        assert session.requests == ["run-a", "run-b"]
        assert session.cdps[0].detached
        session.cdps[1].emit()
        item = await asyncio.wait_for(second.get(), HANG_GUARD_SECONDS)
        assert isinstance(item, bytes)
        await hub.unsubscribe(first)
        assert hub.watcher_count == 1
        await hub.close()

    asyncio.run(run())


def test_leaving_watcher_restores_the_remaining_watchers_run_and_size() -> None:
    """Audit M47: the capture target and size were
    last-writer-wins state, so when the newer watcher left, the
    remaining watcher kept the departed watcher's run and size.
    The capture is a function of the remaining requests now."""

    async def run() -> None:
        session = _Session({"run-a", "run-b"})
        hub = _hub(session)
        first = await hub.subscribe(320, 200, "run-a")
        second = await hub.subscribe(1024, 640, "run-b")
        assert session.requests == ["run-a", "run-b"]
        assert session.cdps[1].starts == [(1024, 640)]

        await hub.unsubscribe(second)
        assert session.requests == ["run-a", "run-b", "run-a"]
        assert session.cdps[1].detached
        assert session.cdps[2].starts == [(320, 200)]
        session.cdps[2].emit()
        item = await asyncio.wait_for(first.get(), HANG_GUARD_SECONDS)
        assert isinstance(item, bytes)
        await hub.close()

    asyncio.run(run())


def test_capture_size_follows_the_remaining_watchers() -> None:
    """Audit M47: the wanted size only grew while any
    watcher remained, so a large watcher leaving kept the capture
    at its size for a small remaining watcher."""

    async def run() -> None:
        session = _Session({"run-a"})
        hub = _hub(session)
        small = await hub.subscribe(320, 200, "run-a")
        large = await hub.subscribe(1024, 640, "run-a")
        assert session.cdps[0].starts == [(320, 200), (1024, 640)]

        await hub.unsubscribe(large)
        assert session.cdps[0].starts == [(320, 200), (1024, 640), (320, 200)]
        assert not session.cdps[0].detached
        await hub.unsubscribe(small)
        await hub.close()

    asyncio.run(run())


def test_unnamed_newest_watcher_wins_and_leaving_restores_the_named_run() -> None:
    """Audit M47: newest request wins, and naming no run is a request
    for the newest run, so an unnamed watcher joining a named one
    moves capture, and leaving gives it back."""

    async def run() -> None:
        session = _Session({"run-a", "run-b"})
        hub = _hub(session)
        named = await hub.subscribe(640, 400, "run-a")
        unnamed = await hub.subscribe(640, 400, None)
        assert session.requests == ["run-a", None]

        await hub.unsubscribe(unnamed)
        assert session.requests == ["run-a", None, "run-a"]
        await hub.unsubscribe(named)
        await hub.close()

    asyncio.run(run())


def test_leaving_watcher_restores_idle_when_the_remaining_run_has_no_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Audit M47: giving capture back to the remaining watcher means
    its idle state too, not the departed watcher's frames, and the
    watchdog follows its page when one appears."""
    monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 0.01)

    async def run() -> None:
        session = _Session({"run-a", "run-b"})
        hub = _hub(session)
        first = await hub.subscribe(640, 400, "run-a")
        second = await hub.subscribe(640, 400, "run-b")
        session.runs.discard("run-a")

        await hub.unsubscribe(second)
        assert not hub.is_capturing
        assert await asyncio.wait_for(first.get(), HANG_GUARD_SECONDS) == BrowserIdle(True)

        session.runs.add("run-a")
        assert await asyncio.wait_for(first.get(), HANG_GUARD_SECONDS) == BrowserIdle(False)
        assert hub.is_capturing
        assert session.requests[-1] == "run-a"
        await hub.close()

    asyncio.run(run())


def test_a_watched_run_without_a_page_shows_idle_until_it_acts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 0.01)

    async def run() -> None:
        session = _Session(set())
        hub = _hub(session)
        subscription = await hub.subscribe(640, 400, "run-a")
        assert await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS) == BrowserIdle(True)
        assert not hub.is_capturing

        # The run's first browser action opens its tab; capture follows it.
        session.runs.add("run-a")
        assert await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS) == BrowserIdle(False)
        assert hub.is_capturing
        session.cdps[0].emit()
        item = await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS)
        assert isinstance(item, bytes)
        await hub.close()

    asyncio.run(run())


def test_capture_moves_to_an_adopted_tab_and_stops_the_old_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 219: the opener still answers CDP after adoption, so capture
    must follow the run's current tab by identity, not by liveness."""
    monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 0.01)

    async def run() -> None:
        session = _Session({"run-a"})
        hub = _hub(session)
        subscription = await hub.subscribe(640, 400, "run-a")
        session.cdps[0].emit()
        assert isinstance(await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS), bytes)

        session.adopt("run-a")
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while len(session.cdps) < 2:
                await asyncio.sleep(0.01)
        assert session.cdps[0].detached
        assert "Page.stopScreencast" in session.cdps[0].commands
        assert session.cdps[1].page == "popup"

        # A late frame from the opener's capture must not leak through;
        # the next frame the watcher sees is the popup's.
        session.cdps[0].emit()
        await asyncio.sleep(0.05)  # Past the frame pacing interval.
        session.cdps[1].emit()
        item = await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS)
        assert isinstance(item, bytes)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(subscription.get(), timeout=0.2)
        await hub.close()

    asyncio.run(run())


def test_watching_a_run_that_never_acts_keeps_the_engine_quiet() -> None:
    async def run() -> None:
        session = _Session(set())
        hub = _hub(session)
        subscription = await hub.subscribe(640, 400, "run-a")
        assert await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS) == BrowserIdle(True)
        assert not hub.is_capturing
        assert session.requests == ["run-a"]
        await hub.close()

    asyncio.run(run())
