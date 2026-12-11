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
    def __init__(self, run_id: str | None) -> None:
        self.run_id = run_id
        self.commands: list[str] = []
        self.detached = False
        self._handler: Callable[[dict[str, object]], None] | None = None

    def on(self, event: str, handler: Callable[[dict[str, object]], None]) -> None:
        assert event == "Page.screencastFrame"
        self._handler = handler

    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object] | None:
        self.commands.append(method)
        if method == "Page.getNavigationHistory":
            return {
                "currentIndex": 0,
                "entries": [{"id": 1, "url": f"https://{self.run_id}.test/"}],
            }
        return None

    async def detach(self) -> None:
        self.detached = True

    def emit(self) -> None:
        assert self._handler is not None
        self._handler(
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

    def has_page(self, run_id: str) -> bool:
        return run_id in self.runs

    def active_run(self) -> str | None:
        return next(iter(self.runs), None)

    async def new_cdp_session(self, run_id: str | None) -> CDPSession:
        self.requests.append(run_id)
        target = run_id if run_id is not None else self.active_run()
        if target is None or target not in self.runs:
            raise BrowserDriverError("the browser page is closed or has not started")
        cdp = _Cdp(target)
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
