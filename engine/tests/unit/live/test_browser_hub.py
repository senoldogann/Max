"""Unit tests: screencast start/stop, frame ack and newest-only delivery."""

import asyncio
import base64
from collections.abc import Callable
from typing import cast

from playwright.async_api import CDPSession

from maxd.browser.driver import ChromeSession
from maxd.live import BrowserLiveHub, decode_frame


class FakeCdp:
    """Records CDP commands and lets the test emit screencast frames."""

    def __init__(self) -> None:
        self.commands: list[tuple[str, dict[str, object]]] = []
        self.detached = False
        self._handler: Callable[[dict[str, object]], None] | None = None

    def on(self, event: str, handler: Callable[[dict[str, object]], None]) -> None:
        assert event == "Page.screencastFrame"
        self._handler = handler

    async def send(self, method: str, params: dict[str, object] | None = None) -> None:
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
        assert frame.sequence == 2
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
