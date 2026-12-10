"""Unit tests: screencast start/stop, frame ack and newest-only delivery."""

import asyncio
import base64
from collections.abc import Callable
from typing import cast

import pytest
from playwright.async_api import CDPSession
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver import ChromeSession
from maxd.live import BrowserLiveHub, LiveSubscription, LiveSubscriptionClosed, decode_frame
from maxd.live import browser as live_browser
from maxd.live.browser import next_send_time


class FakeCdp:
    """Records CDP commands and lets the test emit screencast frames."""

    def __init__(self) -> None:
        self.commands: list[tuple[str, dict[str, object]]] = []
        self.detached = False
        self.dead = False
        self._handler: Callable[[dict[str, object]], None] | None = None

    def on(self, event: str, handler: Callable[[dict[str, object]], None]) -> None:
        assert event == "Page.screencastFrame"
        self._handler = handler

    async def send(self, method: str, params: dict[str, object] | None = None) -> None:
        if self.dead:
            raise PlaywrightError("Target page, context or browser has been closed")
        self.commands.append((method, params or {}))

    async def detach(self) -> None:
        self.detached = True

    def emit(self, session_id: int) -> None:
        assert self._handler is not None
        self._handler(
            {
                "data": base64.b64encode(b"\xff\xd8frame\xff\xd9").decode(),
                "metadata": {"deviceWidth": 640, "deviceHeight": 400, "timestamp": 1.5},
                "sessionId": session_id,
            }
        )


class FakeSession:
    """The slice of ChromeSession the hub uses."""

    def __init__(self, cdp: FakeCdp) -> None:
        self.cdp = cdp
        self.started = False

    async def start(self) -> None:
        self.started = True

    async def new_cdp_session(self) -> CDPSession:
        return cast(CDPSession, self.cdp)


def test_capture_lifecycle_ack_and_newest_frame() -> None:
    async def run() -> None:
        cdp = FakeCdp()
        session = FakeSession(cdp)

        async def provide_session() -> ChromeSession:
            return cast(ChromeSession, session)

        hub = BrowserLiveHub(provide_session)
        subscription = await hub.subscribe(640, 400)
        assert session.started
        assert hub.is_capturing
        assert cdp.commands == [
            (
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": 70,
                    "maxWidth": 640,
                    "maxHeight": 400,
                    "everyNthFrame": 1,
                },
            )
        ]
        cdp.emit(1)
        cdp.emit(2)
        frame = decode_frame(await subscription.get())
        # The second frame arrives inside the pacing interval: acked, not sent.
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


def test_subscription_keeps_only_the_newest_frame() -> None:
    async def run() -> bytes:
        subscription = LiveSubscription()
        subscription.offer(b"old")
        subscription.offer(b"new")
        return await subscription.get()

    assert asyncio.run(run()) == b"new"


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
        subscription = await hub.subscribe(640, 400)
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
            await hub.subscribe(640, 400)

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
        subscription = await hub.subscribe(640, 400)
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
        assert second.commands[0][0] == "Page.startScreencast"
        second.emit(7)
        frame = decode_frame(await asyncio.wait_for(subscription.get(), timeout=1))
        assert frame.sequence == 1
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
        subscription = await hub.subscribe(640, 400)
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
        small = await hub.subscribe(640, 400)
        large = await hub.subscribe(1280, 800)
        bigger = await hub.subscribe(1920, 1080)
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
