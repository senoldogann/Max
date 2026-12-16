"""Browser live view capture: the CDP screencast lifecycle (task 313).

``BrowserCapture`` is the capture half of ``BrowserLiveHub`` in
``browser``: starting, restarting and stopping the screencast, and the
frame and navigation handlers it registers. The capture-identity logic
stays together here: the session capture resolved to, the page its CDP
session is attached to, the identity check the watchdog uses to follow
an adopted tab, and the stale-event drop in both handlers, so a frame
or navigation from a replaced capture never reaches the watchers. The
hub owns the watchers, the lock and the watchdog loop; it provides
``_session``, ``_watchers`` and ``_watch_capture``, and passes the
derived target run to the capture calls.
"""

import asyncio
import base64
import binascii
import logging
import time
from collections.abc import Awaitable, Callable
from typing import cast

from playwright.async_api import CDPSession, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.cdp import cdp_on
from maxd.browser.driver import BrowserDriverError, ChromeSession
from maxd.live.browser_cdp import NoPage, cdp_call, cdp_send, stop_step
from maxd.live.browser_stream import (
    JPEG_QUALITY,
    LiveRequest,
    LiveSubscription,
    as_number,
    frame_interval,
    is_blank_page,
    jpeg_size,
    next_send_time,
)
from maxd.live.frames import FrameType, LiveFrame, StreamKind, encode_frame
from maxd.teardown import finish_teardown

logger = logging.getLogger(__name__)


class BrowserCapture:
    """The screencast capture state and lifecycle, mixed into the hub."""

    # Provided by the hub: the session or its provider, and the
    # watchers frames are fanned out to, with their requests.
    _session: ChromeSession | Callable[[], Awaitable[ChromeSession]]
    _watchers: dict[LiveSubscription, LiveRequest]

    def __init__(self) -> None:
        self._cdp: CDPSession | None = None
        # The session capture last resolved to, and the page its CDP
        # session is attached to. The watchdog compares that page with
        # the watched run's current page: an adopted tab is a different
        # page, so capture moves to it instead of showing the opener.
        self._resolved_session: ChromeSession | None = None
        self._captured_page: Page | None = None
        # The run capture last started on (None: the newest run). The
        # hub compares it with the target the remaining watchers ask
        # for: a different target moves capture even when both runs
        # happen to share a page.
        self._captured_run: str | None = None
        self._capturing = False
        self._max_width = 0
        self._max_height = 0
        self._sequence = 0
        self._next_due = 0.0
        # The newest frame inside its pacing interval, kept raw until
        # the interval elapses: a still page sends no later frame to
        # replace it, so dropping it lost the final picture (task 780).
        # The timer delivers it when due; a newer frame replaces it.
        self._paced_frame: dict[str, object] | None = None
        self._paced_task: asyncio.Task[None] | None = None
        self._ack_tasks: set[asyncio.Task[None]] = set()
        self._watchdog: asyncio.Task[None] | None = None
        # No run has a page right now: watchers are told once, not per probe.
        self._no_page = False
        # Whether the page the screencast shows is blank; None until
        # capture start seeds it from the frame tree. Frames are held
        # while blank, and the watchers hear about every change.
        self._blank: bool | None = None

    async def _watch_capture(self) -> None:
        """The hub's watchdog loop; capture only starts and stops it."""
        raise NotImplementedError

    def _announce_idle(self, idle: bool) -> None:
        for watcher in list(self._watchers):
            watcher.offer_idle(idle)

    def _capture_page_changed(self, run_id: str | None) -> bool:
        """Whether the target run's current page is not the captured one.

        Identity, not URL: an adopted popup is a new page even before it
        navigates, and the opener it replaces still answers CDP probes,
        so liveness alone would keep showing the opener.
        """
        session = self._resolved_session
        if session is None:
            return False
        return session.live_page(run_id) is not self._captured_page

    async def _start_capture(self, width: int, height: int, run_id: str | None) -> None:
        session = self._session
        if not isinstance(session, ChromeSession):
            session = await session()
        self._resolved_session = session
        # Read the page before attaching: if the run adopts a tab while
        # the CDP session opens, the stored page is the older one and
        # the next watchdog tick moves capture again, never the reverse.
        page = session.live_page(run_id)
        try:
            cdp = await session.new_cdp_session(run_id)
        except BrowserDriverError as error:
            raise NoPage from error
        self._cdp = cdp
        self._captured_page = page
        self._captured_run = run_id

        def on_frame(params: dict[str, object]) -> None:
            self._on_screencast_frame(cdp, params)

        def on_navigated(params: dict[str, object]) -> None:
            self._on_frame_navigated(cdp, params)

        cdp_on(cdp, "Page.screencastFrame", on_frame)
        cdp_on(cdp, "Page.frameNavigated", on_navigated)
        try:
            # The Page domain must be enabled for frameNavigated events to
            # arrive; the enable goes first so no navigation is missed.
            await cdp_send(cdp, "Page.enable", {})
            await self._seed_blank_state(cdp)
            await self._send_start(cdp, width, height)
        except BaseException as error:
            self._cdp = None
            self._captured_page = None
            self._captured_run = None
            # Nobody references the session after this, so the detach
            # runs to completion even if the caller is cancelled again
            # while it waits, bounded like the stop teardown's detach.
            await finish_teardown(
                stop_step("live_browser_detach_failed", cdp.detach()),
                pending=error,
                on_failure=self._teardown_failed,
            )
            raise
        self._capturing = True
        self._max_width = width
        self._max_height = height
        self._ensure_watchdog()

    async def _seed_blank_state(self, cdp: CDPSession) -> None:
        """Seed the blank state once from the page capture starts on.

        A fresh shared browser sits on about:blank until a run navigates
        somewhere; without this seed a watcher joining before any
        navigation gets white screencast frames instead of the idle state.
        One Page.getFrameTree call, right after Page.enable and before
        Page.startScreencast; if the call raises it raises like the other
        capture-start CDP calls do. A result with no usable URL keeps the
        last known state, like a navigation event with no URL does.
        """
        result = await cdp_call(cdp, "Page.getFrameTree", {})
        if not isinstance(result, dict):
            return
        tree = cast(dict[str, object], result).get("frameTree")
        if not isinstance(tree, dict):
            return
        frame = cast(dict[str, object], tree).get("frame")
        if not isinstance(frame, dict):
            return
        url = cast(dict[str, object], frame).get("url")
        if isinstance(url, str):
            self._apply_page_url(url)

    def _ensure_watchdog(self) -> None:
        """One watchdog per hub, while anyone watches."""
        if self._watchdog is None or self._watchdog.done():
            self._watchdog = asyncio.create_task(self._watch_capture())

    async def _restart_capture(self, width: int, height: int, run_id: str | None) -> None:
        cdp = self._cdp
        if cdp is None:
            await self._start_capture(width, height, run_id)
            return
        try:
            await cdp_send(cdp, "Page.stopScreencast", {})
            await self._send_start(cdp, width, height)
        except BaseException:
            await self._stop_capture()
            raise
        self._max_width = width
        self._max_height = height

    async def _send_start(self, cdp: CDPSession, width: int, height: int) -> None:
        await cdp_send(
            cdp,
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": JPEG_QUALITY,
                "maxWidth": width,
                "maxHeight": height,
                "everyNthFrame": 1,
            },
        )

    async def _stop_capture(self) -> None:
        self._drop_paced_frame()
        cdp, self._cdp = self._cdp, None
        self._captured_page = None
        self._captured_run = None
        self._capturing = False
        self._blank = None
        self._no_page = False
        self._max_width = 0
        self._max_height = 0
        watchdog = self._watchdog
        if watchdog is not None and watchdog is not asyncio.current_task():
            self._watchdog = None
            watchdog.cancel()
        if cdp is None:
            return
        # The two teardown steps finish even when the caller is
        # cancelled, so the CDP session is always detached; the
        # caller then sees its cancellation. stop_step bounds each
        # step, so the wait is bounded too.
        await finish_teardown(self._teardown_cdp(cdp), on_failure=self._teardown_failed)

    @staticmethod
    def _teardown_failed(error: BaseException) -> None:
        # The caller's cancellation is what it sees; an unexpected
        # teardown failure is still named.
        logger.warning("live_browser_teardown_failed", extra={"error": str(error)})

    async def _teardown_cdp(self, cdp: CDPSession) -> None:
        await stop_step("live_browser_stop_failed", cdp_send(cdp, "Page.stopScreencast", {}))
        await stop_step("live_browser_detach_failed", cdp.detach())

    async def _capture_is_live(self) -> bool:
        """Whether the CDP session capture runs on still answers."""
        cdp = self._cdp
        if cdp is None:
            return False
        try:
            await cdp_send(cdp, "Page.getLayoutMetrics", {})
        except PlaywrightError as error:
            logger.warning("live_browser_stale_session", extra={"error": str(error)})
            return False
        return True

    def _apply_page_url(self, url: str) -> None:
        """Fold one page URL into the blank state and tell the watchers.

        The one path both the capture-start seed and Page.frameNavigated
        use: a change into or out of blank is announced, anything else
        leaves the watchers alone.
        """
        blank = is_blank_page(url)
        if blank == self._blank:
            return
        was_blank = self._blank
        self._blank = blank
        if blank:
            # The paced frame is the page that just went blank: the
            # stale prior picture, never delivered after the idle state.
            self._drop_paced_frame()
        if blank or was_blank:
            self._announce_idle(blank)

    def _on_frame_navigated(self, cdp: CDPSession, params: dict[str, object]) -> None:
        """Follow the page out of (and into) the idle state on navigation.

        The CDP session reports every main-frame navigation, so the
        screencast learns the page left about:blank from the event
        instead of polling its URL. A subframe's navigation is not the
        page the screencast shows and is ignored; a watcher only hears
        about a change into or out of idle, and joining a blank browser
        is told at subscribe time instead.
        """
        if cdp is not self._cdp:
            # The capture this one replaced (an adopted tab moved it):
            # the old page's navigations no longer set the idle state.
            return
        frame = params.get("frame")
        if not isinstance(frame, dict):
            return
        frame = cast(dict[str, object], frame)
        if frame.get("parentId") is not None:
            return
        url = frame.get("url")
        if not isinstance(url, str):
            return
        self._apply_page_url(url)

    def _on_screencast_frame(self, cdp: CDPSession, params: dict[str, object]) -> None:
        if cdp is not self._cdp:
            # A frame from the capture this one replaced (an adopted tab
            # moved it): the old page must not leak into the live view.
            return
        session_id = params.get("sessionId")
        if isinstance(session_id, int):
            task = asyncio.create_task(self._ack(cdp, session_id))
            self._ack_tasks.add(task)
            task.add_done_callback(self._ack_tasks.discard)
        now = time.monotonic()
        if not self._capturing or self._blank:
            return
        if now < self._next_due:
            self._paced_frame = params
            if self._paced_task is None or self._paced_task.done():
                self._paced_task = asyncio.create_task(self._deliver_paced_frame())
            return
        self._drop_paced_frame()
        self._deliver_frame(params, now)

    def _deliver_frame(self, params: dict[str, object], now: float) -> None:
        frame = self._frame_from_event(params)
        if frame is None:
            return
        encoded = encode_frame(frame)
        next_due = next_send_time(self._next_due, now, frame_interval(len(encoded)))
        assert next_due is not None  # The due check above uses this same time.
        self._next_due = next_due
        for watcher in list(self._watchers):
            watcher.offer(encoded)

    async def _deliver_paced_frame(self) -> None:
        """Deliver the kept frame when its pacing interval elapses.

        The wait is recomputed from the due time, so a frame replaced
        while waiting still goes out at the same due time, and a due
        time pushed out by an immediate delivery is honoured. Capture
        stopping or the page going blank drops the frame and cancels
        this task, so a wake-up with nothing kept simply ends.
        """
        while self._paced_frame is not None:
            delay = self._next_due - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
                continue
            params, self._paced_frame = self._paced_frame, None
            if self._capturing and not self._blank:
                self._deliver_frame(params, time.monotonic())

    def _drop_paced_frame(self) -> None:
        self._paced_frame = None
        task, self._paced_task = self._paced_task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    async def _ack(self, cdp: CDPSession, session_id: int) -> None:
        try:
            await cdp_send(cdp, "Page.screencastFrameAck", {"sessionId": session_id})
        except PlaywrightError as error:
            # Expected once capture stops and the CDP session detaches.
            logger.warning(
                "live_browser_ack_failed", extra={"session_id": session_id, "error": str(error)}
            )

    def _frame_from_event(self, params: dict[str, object]) -> LiveFrame | None:
        data = params.get("data")
        if not isinstance(data, str):
            return None
        try:
            payload = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            logger.warning("live_browser_bad_frame")
            return None
        metadata = params.get("metadata")
        fields = cast(dict[str, object], metadata) if isinstance(metadata, dict) else {}
        size = jpeg_size(payload)
        if size is None:
            device_width = as_number(fields.get("deviceWidth"))
            device_height = as_number(fields.get("deviceHeight"))
            if device_width is None or device_height is None:
                return None
            size = (max(int(device_width), 1), max(int(device_height), 1))
        timestamp = as_number(fields.get("timestamp"))
        capture_ms = int(timestamp * 1000) if timestamp is not None else int(time.time() * 1000)
        self._sequence += 1
        return LiveFrame(
            stream=StreamKind.BROWSER,
            frame_type=FrameType.JPEG,
            sequence=self._sequence,
            capture_timestamp_ms=max(capture_ms, 0),
            width=size[0],
            height=size[1],
            payload=payload,
        )
