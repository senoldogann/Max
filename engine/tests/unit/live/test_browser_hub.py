"""Unit tests: screencast start/stop, frame ack and newest-only delivery."""

import asyncio
import base64
import logging
from collections.abc import Callable
from typing import cast

import pytest
from playwright.async_api import CDPSession
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver import ChromeSession
from maxd.live import (
    BrowserIdle,
    BrowserLiveHub,
    LiveSubscription,
    LiveSubscriptionClosed,
    browser_cdp,
    decode_frame,
)
from maxd.live import browser as live_browser
from maxd.live.browser import next_send_time
from support.virtual_clock import run_on_virtual_clock
from support.waits import HANG_GUARD_SECONDS


def _frame_bytes(item: bytes | BrowserIdle) -> bytes:
    """The queued item as a frame; an idle state here fails the test."""
    assert isinstance(item, bytes), item
    return item


class FakeCdp:
    """Records CDP commands and lets the test emit screencast frames."""

    def __init__(self, url: str = "https://example.test/") -> None:
        self.url = url
        self.commands: list[tuple[str, dict[str, object]]] = []
        self.detached = False
        self.dead = False
        self._handlers: dict[str, Callable[[dict[str, object]], None]] = {}

    def on(self, event: str, handler: Callable[[dict[str, object]], None]) -> None:
        assert event in ("Page.screencastFrame", "Page.frameNavigated")
        self._handlers[event] = handler

    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object] | None:
        if self.dead:
            raise PlaywrightError("Target page, context or browser has been closed")
        self.commands.append((method, params or {}))
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": {"url": self.url}}}
        return None

    async def detach(self) -> None:
        self.detached = True

    def emit(self, session_id: int, payload: bytes = b"frame") -> None:
        handler = self._handlers.get("Page.screencastFrame")
        assert handler is not None
        handler(
            {
                "data": base64.b64encode(b"\xff\xd8" + payload + b"\xff\xd9").decode(),
                "metadata": {"deviceWidth": 640, "deviceHeight": 400, "timestamp": 1.5},
                "sessionId": session_id,
            }
        )

    def emit_frame_navigated(self, url: str | None = None) -> None:
        """A main-frame navigation to ``url`` (the fake's URL by default)."""
        handler = self._handlers.get("Page.frameNavigated")
        assert handler is not None
        handler({"frame": {"id": "main", "url": url if url is not None else self.url}})

    def emit_subframe_navigated(self, url: str) -> None:
        """A subframe navigation: not the page the screencast shows."""
        handler = self._handlers.get("Page.frameNavigated")
        assert handler is not None
        handler({"frame": {"id": "child", "parentId": "main", "url": url}})


class FakeSession:
    """The slice of ChromeSession the hub uses."""

    def __init__(self, cdp: FakeCdp) -> None:
        self.cdp = cdp
        self.page = object()

    def live_page(self, run_id: str | None) -> object:
        return self.page

    async def new_cdp_session(self, run_id: str | None) -> CDPSession:
        return cast(CDPSession, self.cdp)


def test_capture_lifecycle_ack_and_newest_frame() -> None:
    async def run() -> None:
        cdp = FakeCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        assert hub.is_capturing
        assert cdp.commands == [
            ("Page.enable", {}),
            ("Page.getFrameTree", {}),
            (
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": 70,
                    "maxWidth": 640,
                    "maxHeight": 400,
                    "everyNthFrame": 1,
                },
            ),
        ]
        cdp.emit(1)
        cdp.emit(2)
        frame = decode_frame(_frame_bytes(await subscription.get()))
        # The second frame arrives inside the pacing interval: acked, and
        # held for its interval instead of sent at once (task 780).
        assert frame.sequence == 1
        assert (frame.width, frame.height) == (640, 400)
        assert frame.capture_timestamp_ms == 1500
        await asyncio.sleep(0)
        assert ("Page.screencastFrameAck", {"sessionId": 1}) in cdp.commands
        assert ("Page.screencastFrameAck", {"sessionId": 2}) in cdp.commands
        await hub.unsubscribe(subscription)
        assert not hub.is_capturing
        assert ("Page.stopScreencast", {}) in cdp.commands
        assert cdp.detached

    asyncio.run(run())


def test_paced_final_frame_is_delivered_when_due() -> None:
    """The silent tail (task 780, dot audit of d7a237a5 finding 5): a
    frame inside the pacing interval was acked and dropped, so when the
    page then went still the last frame never reached the watcher and
    the older picture stayed up as current. The newest paced frame is
    kept and delivered when its interval elapses."""

    async def run() -> None:
        cdp = FakeCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        cdp.emit(1, b"first")
        cdp.emit(2, b"superseded")
        cdp.emit(3, b"final")
        first = decode_frame(
            _frame_bytes(await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS))
        )
        assert first.payload == b"\xff\xd8first\xff\xd9"
        final = decode_frame(
            _frame_bytes(await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS))
        )
        assert final.payload == b"\xff\xd8final\xff\xd9"
        await hub.unsubscribe(subscription)
        await hub.close()

    asyncio.run(run())


def test_frame_behind_a_pending_idle_end_is_delivered() -> None:
    """Idle to active with idle(false) still queued (task 780): the
    first frame of the new page was dropped for the queued idle state,
    and a still page sent no other, so the watcher never saw it. The
    frame waits behind the idle state and follows it."""

    async def run() -> None:
        cdp = FakeCdp(url="about:blank")
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        assert await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS) == BrowserIdle(True)
        cdp.url = "https://example.test/"
        cdp.emit_frame_navigated()
        # The frame lands before the watcher consumes idle(false).
        cdp.emit(1, b"final")
        assert await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS) == BrowserIdle(False)
        frame = decode_frame(
            _frame_bytes(await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS))
        )
        assert frame.payload == b"\xff\xd8final\xff\xd9"
        await hub.unsubscribe(subscription)
        await hub.close()

    asyncio.run(run())


def test_going_blank_drops_the_paced_frame() -> None:
    """A paced frame of the page that just went blank is the stale prior
    picture (task 780): idle replaces it instead of the frame surfacing
    after the idle state as if the blank page were live."""

    async def run() -> None:
        cdp = FakeCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        cdp.emit(1, b"first")
        cdp.emit(2, b"paced")
        cdp.url = "about:blank"
        cdp.emit_frame_navigated()
        assert await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS) == BrowserIdle(True)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(subscription.get(), timeout=0.2)
        await hub.unsubscribe(subscription)
        await hub.close()

    asyncio.run(run())


def test_subscription_keeps_only_the_newest_frame() -> None:
    async def run() -> bytes:
        subscription = LiveSubscription()
        subscription.offer(b"old")
        subscription.offer(b"new")
        item = await subscription.get()
        assert isinstance(item, bytes)
        return item

    assert asyncio.run(run()) == b"new"


def test_blank_page_reports_idle_and_holds_frames() -> None:
    """A blank page sends an idle state instead of white frames, and a
    navigation back to a real page ends idle and resumes frames. The
    blankness is seeded once at capture start from the frame tree, so a
    watcher joining a fresh browser on about:blank hears idle at once,
    with no navigation event; later changes still come from
    frameNavigated."""

    async def run() -> None:
        cdp = FakeCdp(url="about:blank")
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        assert [method for method, _ in cdp.commands] == [
            "Page.enable",
            "Page.getFrameTree",
            "Page.startScreencast",
        ]
        # Idle at once, with no navigation event fired.
        assert await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS) == BrowserIdle(True)
        cdp.emit(1)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(subscription.get(), timeout=0.2)
        cdp.url = "https://example.test/"
        cdp.emit_frame_navigated()
        assert await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS) == BrowserIdle(False)
        cdp.emit(2)
        frame = decode_frame(
            cast(bytes, await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS))
        )
        assert frame.sequence == 1
        await hub.unsubscribe(subscription)
        await hub.close()

    asyncio.run(run())


def test_subframe_navigation_keeps_idle() -> None:
    """A subframe navigating to a real page leaves the idle state alone:
    only the main frame is the page the screencast shows."""

    async def run() -> None:
        cdp = FakeCdp(url="about:blank")
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        cdp.emit_frame_navigated()
        assert await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS) == BrowserIdle(True)
        cdp.emit_subframe_navigated("https://example.test/")
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(subscription.get(), timeout=0.2)
        await hub.unsubscribe(subscription)
        await hub.close()

    asyncio.run(run())


def test_active_page_sends_no_idle_state() -> None:
    """Watching a real page yields frames and no idle message: the wire
    stays binary while there is a page to show."""

    async def run() -> None:
        cdp = FakeCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(subscription.get(), timeout=0.2)
        cdp.emit(1)
        frame = decode_frame(
            cast(bytes, await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS))
        )
        assert frame.sequence == 1
        await hub.unsubscribe(subscription)
        await hub.close()

    asyncio.run(run())


def test_late_subscriber_learns_a_blank_browser() -> None:
    """A watcher joining after the page went blank is told at once."""

    async def run() -> None:
        cdp = FakeCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        first = await hub.subscribe(640, 400, None)
        cdp.url = "about:blank"
        cdp.emit_frame_navigated()
        assert await asyncio.wait_for(first.get(), HANG_GUARD_SECONDS) == BrowserIdle(True)
        second = await hub.subscribe(640, 400, None)
        assert await asyncio.wait_for(second.get(), HANG_GUARD_SECONDS) == BrowserIdle(True)
        await hub.unsubscribe(first)
        await hub.unsubscribe(second)
        await hub.close()

    asyncio.run(run())


@pytest.mark.parametrize(("fps", "expected"), [(30, 300), (live_browser.MAX_FPS, 420)])
def test_pacing_holds_a_steady_rate_from_a_faster_jittery_source(fps: int, expected: int) -> None:
    interval = 1 / fps
    next_due = 0.0
    sent = 0
    for index in range(600):
        jitter = 0.002 if index % 2 else -0.002
        now = 1.0 + index / 60 + jitter
        due = next_send_time(next_due, now, interval)
        if due is not None:
            next_due = due
            sent += 1
    assert expected - 2 <= sent <= expected + 2


def test_close_stops_capture_and_ends_watchers() -> None:
    async def run() -> None:
        cdp = FakeCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        await hub.close()
        await hub.close()
        assert not hub.is_capturing
        assert hub.watcher_count == 0
        assert ("Page.stopScreencast", {}) in cdp.commands
        assert cdp.detached
        with pytest.raises(LiveSubscriptionClosed) as caught:
            await subscription.get()
        assert caught.value.error is None
        with pytest.raises(RuntimeError, match="live hub is closed"):
            await hub.subscribe(640, 400, None)

    asyncio.run(run())


def test_stale_session_restarts_capture_for_remaining_watchers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 0.01)

    async def run() -> None:
        first, second = FakeCdp(), FakeCdp()
        sessions = [FakeSession(first), FakeSession(second)]
        current = 0

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, sessions[current])

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        # The browser closes and restarts: the old CDP session is dead and
        # the provider now hands out the new session.
        first.dead = True
        current = 1
        for _ in range(200):
            if second.commands:
                break
            await asyncio.sleep(0.01)
        assert hub.is_capturing
        assert hub.watcher_count == 1
        assert first.detached
        assert [method for method, _ in second.commands[:3]] == [
            "Page.enable",
            "Page.getFrameTree",
            "Page.startScreencast",
        ]
        second.emit(7)
        frame = decode_frame(
            _frame_bytes(await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS))
        )
        assert frame.sequence == 1
        await hub.close()

    asyncio.run(run())


class _FailingEnableCdp(FakeCdp):
    """A CDP session whose page refuses to enable the Page domain."""

    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object] | None:
        if method == "Page.enable":
            raise PlaywrightError("Target page, context or browser has been closed")
        return await super().send(method, params)


class _BlockingStopCdp(FakeCdp):
    """A CDP session whose stopScreencast blocks until released, so a
    subscribe can be cancelled while the old capture is stopping."""

    def __init__(self) -> None:
        super().__init__()
        self.entered_stop = asyncio.Event()
        self.release_stop = asyncio.Event()

    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object] | None:
        if method == "Page.stopScreencast":
            self.entered_stop.set()
            await self.release_stop.wait()
        return await super().send(method, params)


class _PerRunSession:
    """One CDP session per run, so a subscribe to run B can be told apart
    from the capture on run A."""

    def __init__(self) -> None:
        self.cdps: dict[str | None, list[FakeCdp]] = {}
        self.page = object()
        # Set when a subscribe to run B reaches new_cdp_session; the test
        # cancels it there. Released only if a test wants B to proceed.
        self.entered_b = asyncio.Event()
        self.release_b = asyncio.Event()
        self.fail_b_enable = False
        self.block_a_stop = False

    def live_page(self, run_id: str | None) -> object:
        return self.page

    async def new_cdp_session(self, run_id: str | None) -> CDPSession:
        if run_id == "A" and self.block_a_stop and not self.cdps.get("A"):
            cdp: FakeCdp = _BlockingStopCdp()
        elif run_id == "B" and self.fail_b_enable:
            cdp = _FailingEnableCdp()
        else:
            cdp = FakeCdp()
        self.cdps.setdefault(run_id, []).append(cdp)
        if run_id == "B" and not self.fail_b_enable:
            self.entered_b.set()
            await self.release_b.wait()
        return cast(CDPSession, cdp)


def test_cancelled_subscribe_keeps_the_other_watcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 412 (N-C2e-1): cancelling one watcher's subscribe to another
    run ends only that watcher; the first watcher keeps its stream."""
    monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 0.01)

    async def run() -> None:
        session = _PerRunSession()

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        first = await hub.subscribe(640, 400, "A")
        assert hub.is_capturing
        second_task = asyncio.create_task(hub.subscribe(640, 400, "B"))
        await asyncio.wait_for(session.entered_b.wait(), HANG_GUARD_SECONDS)
        second_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(second_task, HANG_GUARD_SECONDS)
        assert hub.watcher_count == 1
        # The watchdog restarts capture on the run the first watcher had.
        for _ in range(200):
            if hub.is_capturing:
                break
            await asyncio.sleep(0.01)
        assert hub.is_capturing
        assert hub.watcher_count == 1
        a_cdps = session.cdps["A"]
        assert len(a_cdps) == 2
        a_cdps[1].emit(7)
        frame = decode_frame(_frame_bytes(await asyncio.wait_for(first.get(), HANG_GUARD_SECONDS)))
        assert frame.sequence == 1
        await hub.unsubscribe(first)
        await hub.close()

    asyncio.run(run())


def test_failed_subscribe_to_another_run_keeps_the_other_watcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 412 (N-C2e-1): a subscribe that fails on another run's page
    ends only the failing watcher; the first watcher keeps its stream."""
    monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 0.01)

    async def run() -> None:
        session = _PerRunSession()
        session.fail_b_enable = True

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        first = await hub.subscribe(640, 400, "A")
        assert hub.is_capturing
        with pytest.raises(PlaywrightError):
            await hub.subscribe(640, 400, "B")
        assert hub.watcher_count == 1
        # The watchdog restarts capture on the run the first watcher had.
        for _ in range(200):
            if hub.is_capturing:
                break
            await asyncio.sleep(0.01)
        assert hub.is_capturing
        assert hub.watcher_count == 1
        a_cdps = session.cdps["A"]
        assert len(a_cdps) == 2
        a_cdps[1].emit(7)
        frame = decode_frame(_frame_bytes(await asyncio.wait_for(first.get(), HANG_GUARD_SECONDS)))
        assert frame.sequence == 1
        await hub.unsubscribe(first)
        await hub.close()

    asyncio.run(run())


def test_cancelled_subscribe_during_run_switch_keeps_the_other_watcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 412 round 2 (review finding 1): cancelling a subscribe while
    the old capture is stopping ends only that watcher; the first watcher
    keeps its stream on its run, and no ghost subscription is left."""
    monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 0.01)

    async def run() -> None:
        session = _PerRunSession()
        session.block_a_stop = True

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        first = await hub.subscribe(640, 400, "A")
        assert hub.is_capturing
        second_task = asyncio.create_task(hub.subscribe(640, 400, "B"))
        stopping = cast(_BlockingStopCdp, session.cdps["A"][0])
        await asyncio.wait_for(stopping.entered_stop.wait(), HANG_GUARD_SECONDS)
        second_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(second_task, HANG_GUARD_SECONDS)
        assert hub.watcher_count == 1
        # The watchdog restarts capture on the run the first watcher had.
        for _ in range(200):
            if hub.is_capturing:
                break
            await asyncio.sleep(0.01)
        assert hub.is_capturing
        assert hub.watcher_count == 1
        a_cdps = session.cdps["A"]
        assert len(a_cdps) == 2
        a_cdps[1].emit(7)
        frame = decode_frame(_frame_bytes(await asyncio.wait_for(first.get(), HANG_GUARD_SECONDS)))
        assert frame.sequence == 1
        await hub.unsubscribe(first)
        assert hub.watcher_count == 0
        assert not hub.is_capturing
        await hub.close()

    asyncio.run(run())


def test_lone_failed_subscribe_resets_the_followed_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 412 round 2 (review finding 2): a lone subscribe that fails
    leaves no run behind: the next watcher, naming no run, follows the
    newest run instead of the failed one."""
    monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 0.01)

    async def run() -> None:
        session = _PerRunSession()
        session.fail_b_enable = True

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        with pytest.raises(PlaywrightError):
            await hub.subscribe(640, 400, "B")
        assert hub.watcher_count == 0
        watcher = await hub.subscribe(640, 400, None)
        assert hub.is_capturing
        assert len(session.cdps["B"]) == 1
        assert len(session.cdps[None]) == 1
        await hub.unsubscribe(watcher)
        await hub.close()

    asyncio.run(run())


def test_stale_session_that_cannot_restart_ends_watchers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 0.01)

    async def run() -> None:
        cdp = FakeCdp()
        session = FakeSession(cdp)
        broken = False

        async def provide_session() -> ChromeSession:
            if broken:
                raise RuntimeError("Max browser service is closed")
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        cdp.dead = True
        broken = True
        for _ in range(200):
            if hub.watcher_count == 0:
                break
            await asyncio.sleep(0.01)
        assert not hub.is_capturing
        assert hub.watcher_count == 0
        with pytest.raises(LiveSubscriptionClosed) as caught:
            await subscription.get()
        assert caught.value.error == "browser unavailable"

    asyncio.run(run())


def test_screencast_caps_large_previews_without_upscaling_smaller_ones() -> None:
    async def run() -> None:
        cdp = FakeCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        small = await hub.subscribe(640, 400, None)
        large = await hub.subscribe(1280, 800, None)
        bigger = await hub.subscribe(1920, 1080, None)
        starts = [settings for method, settings in cdp.commands if method == "Page.startScreencast"]
        assert [(settings["maxWidth"], settings["maxHeight"]) for settings in starts] == [
            (640, 400),
            (1024, 640),
        ]
        for watcher in (small, large, bigger):
            await hub.unsubscribe(watcher)
        await hub.close()

    asyncio.run(run())


def test_frame_interval_limits_heavier_pages_without_slowing_small_frames() -> None:
    assert live_browser.frame_interval(5360) == 1 / 42
    assert live_browser.frame_interval(10_000) == pytest.approx(10_000 / 245_000)

    due = 0.0
    sent = 0
    for index in range(600):
        now = 1.0 + index / 60
        next_due = next_send_time(due, now, live_browser.frame_interval(10_000))
        if next_due is not None:
            due = next_due
            sent += 1
    # A large frame may send immediately, but the long-run rate accounts for every byte.
    assert 240 <= sent <= 246


def test_stop_after_page_closed_logs_at_debug_not_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class ClosedCdp(FakeCdp):
        async def detach(self) -> None:
            raise PlaywrightError("Target page, context or browser has been closed")

    async def run() -> None:
        cdp = ClosedCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        await hub.subscribe(640, 400, None)
        # The run's tab closed under the screencast (task 138).
        cdp.dead = True
        with caplog.at_level(logging.DEBUG, logger="maxd.live.browser_cdp"):
            await hub.close()

    asyncio.run(run())
    stops = [r for r in caplog.records if r.getMessage().startswith("live_browser_")]
    assert {r.getMessage() for r in stops} == {
        "live_browser_stop_failed",
        "live_browser_detach_failed",
    }
    assert all(r.levelno == logging.DEBUG for r in stops)


def test_stop_capture_is_bounded_when_page_never_answers() -> None:
    class HangingCdp(FakeCdp):
        async def send(
            self, method: str, params: dict[str, object] | None = None
        ) -> dict[str, object] | None:
            if method == "Page.stopScreencast":
                await asyncio.sleep(60)
            return await super().send(method, params)

        async def detach(self) -> None:
            await asyncio.sleep(60)

    async def run() -> float:
        cdp = HangingCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        await hub.subscribe(640, 400, None)
        started = asyncio.get_running_loop().time()
        await hub.close()
        return asyncio.get_running_loop().time() - started

    # Virtual time: the stop and the detach each give up at their bound.
    assert run_on_virtual_clock(run()) == pytest.approx(2 * browser_cdp.STOP_TIMEOUT_SECONDS)


def test_cancelled_subscribe_still_detaches_the_old_session() -> None:
    """The bug (task 468, found by the task 412 round 2 re-check):
    _stop_capture awaited stopScreencast and then detach, so a
    subscribe cancelled in the first await skipped the detach and
    the old CDP session stayed attached to the page. The caller
    waits for the teardown now, still holding the hub lock, so a
    new subscribe cannot attach while the old session is attached;
    the caller still sees its cancellation. Fails on 710a6d0:
    detached is False after the held stop is released."""

    async def run() -> None:
        session = _PerRunSession()
        session.block_a_stop = True

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        first = await hub.subscribe(640, 400, "A")
        second_task = asyncio.create_task(hub.subscribe(640, 400, "B"))
        stopping = cast(_BlockingStopCdp, session.cdps["A"][0])
        await asyncio.wait_for(stopping.entered_stop.wait(), HANG_GUARD_SECONDS)
        second_task.cancel()
        third_task = asyncio.create_task(hub.subscribe(640, 400, "A"))
        # Queued behind both tasks' next steps: the cancellation is
        # delivered and the third subscribe has tried the lock.
        yielded = asyncio.Event()
        asyncio.get_running_loop().call_soon(yielded.set)
        await asyncio.wait_for(yielded.wait(), HANG_GUARD_SECONDS)
        # The cancelled caller is still waiting for the detach, and
        # the new subscribe has not got past the hub lock.
        assert not second_task.done()
        assert not stopping.detached
        assert not third_task.done()
        assert hub.watcher_count == 2
        stopping.release_stop.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(second_task, HANG_GUARD_SECONDS)
        assert stopping.detached
        third = await asyncio.wait_for(third_task, HANG_GUARD_SECONDS)
        assert hub.watcher_count == 2
        await hub.unsubscribe(first)
        await hub.unsubscribe(third)
        await hub.close()

    asyncio.run(run())


def test_cancelled_unsubscribe_still_detaches_the_session() -> None:
    """The same leak on unsubscribe (task 468): cancelling it during
    its stop left the CDP session attached, with nobody referencing
    it. Fails on 710a6d0: detached is False. The cancel count is
    the caller's own: one plain cancel leaves cancelling() at 1."""

    async def run() -> None:
        cdp = _BlockingStopCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        leaving = asyncio.create_task(hub.unsubscribe(subscription))
        await asyncio.wait_for(cdp.entered_stop.wait(), HANG_GUARD_SECONDS)
        leaving.cancel()
        cdp.release_stop.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(leaving, HANG_GUARD_SECONDS)
        assert leaving.cancelling() == 1
        assert cdp.detached
        assert hub.watcher_count == 0
        assert not hub.is_capturing
        await hub.close()

    asyncio.run(run())


def test_teardown_failure_after_a_cancel_is_logged_not_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Task 468 round 2: a teardown step that fails with an error
    stop_step does not catch, after the caller was cancelled, must
    not replace the caller's cancellation; it is logged instead.
    With the shielded await this raised RuntimeError and the
    warning branch never ran."""

    class FailingDetachCdp(_BlockingStopCdp):
        async def detach(self) -> None:
            raise RuntimeError("driver connection closed")

    async def run() -> None:
        cdp = FailingDetachCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        leaving = asyncio.create_task(hub.unsubscribe(subscription))
        await asyncio.wait_for(cdp.entered_stop.wait(), HANG_GUARD_SECONDS)
        leaving.cancel()
        cdp.release_stop.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(leaving, HANG_GUARD_SECONDS)
        await hub.close()

    with caplog.at_level(logging.WARNING, logger="maxd.live.browser_capture"):
        asyncio.run(run())
    failures = [r for r in caplog.records if r.getMessage() == "live_browser_teardown_failed"]
    assert len(failures) == 1
    assert failures[0].levelno == logging.WARNING


def test_timeout_then_outside_cancel_still_ends_cancelled() -> None:
    """Task 468 round 2: a caller under asyncio.timeout whose
    time-out fires during the stop, then cancelled from outside,
    ends with CancelledError, not TimeoutError. Undoing each
    cancel with uncancel() lost the outside cancel and the
    timeout converted the ending to TimeoutError."""

    async def run() -> None:
        cdp = _BlockingStopCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400, None)
        deadline = asyncio.timeout(60)

        async def leave() -> None:
            async with deadline:
                await hub.unsubscribe(subscription)

        leaving = asyncio.create_task(leave())
        await asyncio.wait_for(cdp.entered_stop.wait(), HANG_GUARD_SECONDS)
        loop = asyncio.get_running_loop()
        deadline.reschedule(loop.time() + 0.05)

        async def timeout_fired() -> None:
            while leaving.cancelling() == 0:
                await asyncio.sleep(0)

        await asyncio.wait_for(timeout_fired(), HANG_GUARD_SECONDS)
        # Queued behind the leaving task's next step: the time-out
        # cancel is delivered and caught before the outside cancel.
        yielded = asyncio.Event()
        loop.call_soon(yielded.set)
        await asyncio.wait_for(yielded.wait(), HANG_GUARD_SECONDS)
        assert not leaving.done()
        assert not cdp.detached
        leaving.cancel()
        cdp.release_stop.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(leaving, HANG_GUARD_SECONDS)
        assert cdp.detached
        await hub.close()

    asyncio.run(run())


def test_cancelled_start_still_detaches_its_session() -> None:
    """The bug (task 502, found by the review of task 468): the
    _start_capture cleanup awaited detach unprotected, so a start
    cancelled once and again during that detach left the CDP session
    attached with nobody referencing it. Fails on the base: the task
    is done after the second cancel and detached is False."""

    class HeldStartCdp(FakeCdp):
        def __init__(self) -> None:
            super().__init__()
            self.entered_enable = asyncio.Event()
            self.entered_detach = asyncio.Event()
            self.release_detach = asyncio.Event()

        async def send(
            self, method: str, params: dict[str, object] | None = None
        ) -> dict[str, object] | None:
            if method == "Page.enable":
                self.entered_enable.set()
                await asyncio.Event().wait()
            return await super().send(method, params)

        async def detach(self) -> None:
            self.entered_detach.set()
            await self.release_detach.wait()
            self.detached = True

    async def run() -> None:
        cdp = HeldStartCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscribing = asyncio.create_task(hub.subscribe(640, 400, None))
        await asyncio.wait_for(cdp.entered_enable.wait(), HANG_GUARD_SECONDS)
        subscribing.cancel()
        await asyncio.wait_for(cdp.entered_detach.wait(), HANG_GUARD_SECONDS)
        subscribing.cancel()
        # Queued behind the subscribing task's next step: the second
        # cancellation is delivered before this resumes.
        yielded = asyncio.Event()
        asyncio.get_running_loop().call_soon(yielded.set)
        await asyncio.wait_for(yielded.wait(), HANG_GUARD_SECONDS)
        assert not subscribing.done()
        cdp.release_detach.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(subscribing, HANG_GUARD_SECONDS)
        assert subscribing.cancelling() == 2
        assert cdp.detached
        assert hub.watcher_count == 0
        assert not hub.is_capturing
        await hub.close()

    asyncio.run(run())


def test_failed_start_detach_is_bounded_when_page_never_answers() -> None:
    """Task 502: the _start_capture cleanup detach had no bound, so a
    page that never answers stalled the caller for as long as
    Playwright waits. It gives up at the stop bound now, and the
    start's own error is what the caller sees. Fails on the base:
    the detach holds for its full sixty seconds."""

    class HangingDetachCdp(_FailingEnableCdp):
        async def detach(self) -> None:
            await asyncio.sleep(60)

    async def run() -> float:
        cdp = HangingDetachCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        started = asyncio.get_running_loop().time()
        with pytest.raises(PlaywrightError):
            await hub.subscribe(640, 400, None)
        return asyncio.get_running_loop().time() - started

    assert run_on_virtual_clock(run()) == pytest.approx(browser_cdp.STOP_TIMEOUT_SECONDS)
