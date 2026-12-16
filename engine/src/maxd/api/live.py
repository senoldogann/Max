"""``GET /v1/live``: the binary live-view WebSocket."""

import asyncio
import json
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import cast

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from maxd.api.auth import API_VERSION, API_VERSION_MISMATCH, api_version_error, api_version_matches
from maxd.live import BrowserIdle, BrowserLiveHub, LiveSubscription, LiveSubscriptionClosed
from maxd.live.browser_input import InputUnavailable
from maxd.live.control import (
    Control,
    DesktopAck,
    Input,
    KeyFrame,
    Presence,
    Stop,
    Watch,
    parse_control,
)
from maxd.live.desktop import DesktopLiveHub, DesktopSubscription
from maxd.live.desktop_capture import DesktopLiveError
from maxd.live.frames import StreamKind
from maxd.live.handoff import Holder, OwnerControl, holder
from maxd.live.messages import (
    LiveBrowserIdleMessage,
    LiveErrorMessage,
    LiveHandOverReplyMessage,
    LiveServerMessage,
    LiveTokenMessage,
    LiveVersionMismatchMessage,
)
from maxd.notify.presence import ClientPresence
from maxd.pairing.sessions import DeviceSessions
from maxd.store.device_status import is_active

# Browser could not start: JSON error, then the socket closes with this, not 1011.
BROWSER_UNAVAILABLE_CODE = 4500
DESKTOP_UNAVAILABLE_CODE = 4501

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _LiveEnd:
    code: int
    payload: LiveServerMessage | None = None


def _desktop_error(error: DesktopLiveError) -> _LiveEnd:
    return _LiveEnd(DESKTOP_UNAVAILABLE_CODE, LiveErrorMessage(code=error.code, error=str(error)))


async def _send_message(websocket: WebSocket, message: LiveServerMessage) -> None:
    await websocket.send_json(message.model_dump(exclude_none=True))


def _json_object(text: str | None) -> dict[str, object] | None:
    """``text`` parsed as a JSON object, or ``None`` when it is not one."""
    if text is None:
        return None
    try:
        parsed = cast(object, json.loads(text))
    except ValueError:
        return None
    return cast(dict[str, object], parsed) if isinstance(parsed, dict) else None


async def _receive_object(websocket: WebSocket) -> dict[str, object] | None:
    """The next client message as a JSON object; ``None`` for binary or non-object text."""
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(cast(int, message.get("code", 1000)))
    text = cast(object, message.get("text"))
    return _json_object(text if isinstance(text, str) else None)


async def _send_live_frames(
    websocket: WebSocket,
    subscription: LiveSubscription | DesktopSubscription,
    send_lock: asyncio.Lock,
    desktop: DesktopLiveHub,
) -> _LiveEnd | None:
    """Forward newest frames to one watcher until cancelled or disconnected."""
    try:
        while True:
            if isinstance(subscription, DesktopSubscription):
                packet = await subscription.get_packet()
                async with send_lock:
                    if subscription.prepare_send(packet):
                        async with asyncio.timeout(1):
                            await websocket.send_bytes(packet.wire)
                    elif subscription.needs_fresh_key():
                        desktop.request_key(subscription)
            else:
                item = await subscription.get()
                async with send_lock:
                    if isinstance(item, BrowserIdle):
                        # The browser went idle, or stopped being idle:
                        # the watcher shows the idle state instead of a
                        # white frame, and no timer is involved.
                        await _send_message(
                            websocket, LiveBrowserIdleMessage(browser_idle=item.idle)
                        )
                    else:
                        await websocket.send_bytes(item)
    except DesktopLiveError as error:
        return _desktop_error(error)
    except LiveSubscriptionClosed as closed:
        if closed.error is None:
            return None
        return _LiveEnd(BROWSER_UNAVAILABLE_CODE, LiveErrorMessage(error=closed.error))
    except WebSocketDisconnect:
        return None
    except Exception:
        logger.exception("live_sender_failed")
        if isinstance(subscription, DesktopSubscription):
            return _desktop_error(
                DesktopLiveError("desktop_unavailable", "Desktop is unavailable.")
            )
        return _LiveEnd(1011)


async def _close_live(websocket: WebSocket, ending: _LiveEnd) -> None:
    try:
        async with asyncio.timeout(1):
            if ending.payload is not None:
                await _send_message(websocket, ending.payload)
            await websocket.close(code=ending.code)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("live_socket_close_failed")


async def _authenticate_live(websocket: WebSocket, sessions: DeviceSessions) -> int | None:
    """Read the first message as ``{"token": ...}``; close with 4401 unless it is valid."""
    try:
        auth = await asyncio.wait_for(_receive_object(websocket), timeout=10)
    except TimeoutError:
        auth = None
    try:
        token = LiveTokenMessage.model_validate(auth).token if auth is not None else None
    except ValidationError:
        token = None
    device = sessions.store.lookup(token) if token is not None else None
    if device is not None and is_active(device.pending_until, device.revoked_at):
        sessions.authenticated(device, sessions.now())
        return device.id
    await websocket.close(code=4401)
    return None


@dataclass(slots=True)
class _Viewer:
    browser: BrowserLiveHub
    desktop: DesktopLiveHub
    control: OwnerControl
    run_is_live: Callable[[str], bool]
    #: This connection's device and the shared foreground registry.
    device_id: int
    presence: ClientPresence
    #: This connection, as the owner holding control of a run.
    connection: str = field(default_factory=lambda: secrets.token_hex(8))
    subscription: LiveSubscription | DesktopSubscription | None = None
    sender: asyncio.Task[None] | None = None
    ended: asyncio.Event = field(default_factory=asyncio.Event)
    terminal: _LiveEnd | None = None

    async def stop(self) -> None:
        task, self.sender = self.sender, None
        watched, self.subscription = self.subscription, None
        try:
            if task is not None:
                task.cancel()
                (result,) = await asyncio.gather(task, return_exceptions=True)
                if isinstance(result, BaseException) and not isinstance(
                    result, asyncio.CancelledError
                ):
                    logger.error("live_sender_join_failed", exc_info=result)
        finally:
            if isinstance(watched, DesktopSubscription):
                await self.desktop.unsubscribe(watched)
            elif watched is not None:
                await self.browser.unsubscribe(watched)

    async def start(
        self, watch: Watch, websocket: WebSocket, lock: asyncio.Lock
    ) -> _LiveEnd | None:
        await self.stop()
        try:
            if watch.kind is StreamKind.DESKTOP:
                self.subscription = await self.desktop.subscribe(watch.width, watch.height)
            else:
                self.subscription = await self.browser.subscribe(
                    watch.width, watch.height, watch.run_id
                )
        except DesktopLiveError as error:
            return _desktop_error(error)
        except Exception:
            logger.exception("live_subscribe_failed")
            if watch.kind is StreamKind.DESKTOP:
                return _desktop_error(
                    DesktopLiveError("desktop_unavailable", "Desktop is unavailable.")
                )
            return _LiveEnd(BROWSER_UNAVAILABLE_CODE, LiveErrorMessage(error="browser unavailable"))
        self.sender = asyncio.create_task(self._send(websocket, self.subscription, lock))
        return None

    async def _send(
        self,
        websocket: WebSocket,
        watched: LiveSubscription | DesktopSubscription,
        send_lock: asyncio.Lock,
    ) -> None:
        self.terminal = await _send_live_frames(websocket, watched, send_lock, self.desktop)
        self.ended.set()


def _acknowledge(viewer: _Viewer, sequence: object) -> bool:
    watched = viewer.subscription
    if isinstance(watched, DesktopSubscription):
        valid, request_key = watched.acknowledge(sequence)
        if valid:
            if request_key:
                viewer.desktop.request_key(watched)
            return True
    else:
        logger.warning("desktop_ack_without_watch")
    return False


async def _hand_over(
    websocket: WebSocket, viewer: _Viewer, command: Control, send_lock: asyncio.Lock
) -> None:
    """Give the owner control of a run, or hand it back; reply who holds it.

    A take-over of a run that is not live is refused and stores
    nothing, so the reply names the agent. A hand-back that ends the
    hold lets go of buttons the owner's input left down.
    """
    if command.holder is Holder.OWNER:
        state = viewer.control.take_over_if_live(
            command.run_id, viewer.connection, command.finish_step, viewer.run_is_live
        )
        if viewer.connection in state.owners:
            # The owner drives now: Max's pointer and badge leave the tab (task 608).
            await viewer.browser.hide_cursor(command.run_id)
    else:
        before = viewer.control.get(command.run_id)
        state = viewer.control.hand_back(command.run_id, viewer.connection)
        if before.owners and not state.owners:
            await viewer.browser.release_input(command.run_id, state.tally.buttons_down)
    async with send_lock:
        await _send_message(
            websocket,
            LiveHandOverReplyMessage(control=holder(state), run_id=command.run_id),
        )


async def _owner_input(
    websocket: WebSocket, viewer: _Viewer, command: Input, send_lock: asyncio.Lock
) -> None:
    """Do one batch of the owner's input on the held run's page.

    Accepted only from the connection that holds the run; the batch is
    counted (clicks, scrolls, typed) before it is sent, and nothing of
    it is stored or logged. Success is silent, like a desktop ACK; a
    refusal answers the usual ``{"error": ...}`` and echoes no input.
    """
    before = viewer.control.get(command.run_id).tally
    if viewer.control.record_input(command.run_id, viewer.connection, command.batch.events) is None:
        async with send_lock:
            await _send_message(
                websocket, LiveErrorMessage(error="the run is not held by this connection")
            )
        return
    try:
        await viewer.browser.send_input(command.run_id, command.batch.events, before)
    except InputUnavailable:
        async with send_lock:
            await _send_message(
                websocket, LiveErrorMessage(error="the held page cannot take input right now")
            )


async def _controls(
    websocket: WebSocket, viewer: _Viewer, send_lock: asyncio.Lock
) -> _LiveEnd | None:
    try:
        while True:
            fields = await _receive_object(websocket)
            command = parse_control(fields) if fields is not None else "expected a JSON object"
            match command:
                case Presence(foreground):
                    viewer.presence.report(viewer.device_id, foreground)
                case DesktopAck(sequence):
                    if not _acknowledge(viewer, sequence):
                        return _LiveEnd(1008)
                case Stop():
                    await viewer.stop()
                case KeyFrame() if isinstance(viewer.subscription, DesktopSubscription):
                    # A resync inside the floor is remembered; its key
                    # is forced when it applies, not requested now.
                    if viewer.subscription.resync():
                        viewer.desktop.request_key(viewer.subscription)
                case KeyFrame():
                    async with send_lock:
                        await _send_message(
                            websocket, LiveErrorMessage(error="desktop is not being watched")
                        )
                case Watch():
                    ending = await viewer.start(command, websocket, send_lock)
                    if ending is not None:
                        return ending
                case Control():
                    await _hand_over(websocket, viewer, command, send_lock)
                case Input():
                    await _owner_input(websocket, viewer, command, send_lock)
                case str():
                    async with send_lock:
                        await _send_message(websocket, LiveErrorMessage(error=command))
    except WebSocketDisconnect:
        return None


async def _watch(websocket: WebSocket, viewer: _Viewer) -> _LiveEnd | None:
    reading = asyncio.create_task(_controls(websocket, viewer, asyncio.Lock()))
    ended = asyncio.create_task(viewer.ended.wait())
    try:
        await asyncio.wait((reading, ended), return_when=asyncio.FIRST_COMPLETED)
        if reading.done():
            ending = await reading
            if ending is not None:
                return ending
        return viewer.terminal
    finally:
        # A connection that ends while it holds a run never strands the agent;
        # first, so a second cancellation cannot skip it. Buttons its
        # input left down are let go on the page.
        for run_id, buttons in viewer.control.hand_back_all(viewer.connection):
            await viewer.browser.release_input(run_id, buttons)
        reading.cancel()
        ended.cancel()
        await asyncio.gather(reading, ended, return_exceptions=True)
        await viewer.stop()


def register_live_route(
    app: FastAPI,
    sessions: DeviceSessions,
    hub: BrowserLiveHub,
    desktop: DesktopLiveHub,
    control: OwnerControl,
    run_is_live: Callable[[str], bool],
    presence: ClientPresence,
) -> None:
    """Register the device-authenticated binary live-view WebSocket."""

    @app.websocket("/v1/live")
    async def live(websocket: WebSocket) -> None:
        await websocket.accept()
        if not api_version_matches(websocket.headers):
            # The live view is a protected device route too; a socket
            # cannot answer HTTP 426, so it carries the same code and
            # closes with 4426 before any token is read.
            await _send_message(
                websocket,
                LiveVersionMismatchMessage(
                    code=API_VERSION_MISMATCH,
                    error=api_version_error(websocket.headers),
                    api_version=API_VERSION,
                ),
            )
            await websocket.close(code=4426)
            return
        try:
            device_id = await _authenticate_live(websocket, sessions)
        except WebSocketDisconnect:
            return
        if device_id is None:
            return
        viewer = _Viewer(hub, desktop, control, run_is_live, device_id, presence)
        ending = await _end_after_watch(websocket, sessions, device_id, viewer)
        if ending is not None:
            # Close last. A peer can leave as soon as it receives a close; the
            # watcher, reader and sender must already have been retired.
            await _close_live(websocket, ending)


async def _end_after_watch(
    websocket: WebSocket,
    sessions: DeviceSessions,
    device_id: int,
    viewer: _Viewer,
) -> _LiveEnd | None:
    with sessions.watch(device_id) as revoked:
        watching = asyncio.create_task(_watch(websocket, viewer))
        stopping = asyncio.create_task(revoked.wait())
        try:
            await asyncio.wait((watching, stopping), return_when=asyncio.FIRST_COMPLETED)
            if revoked.is_set():
                return _LiveEnd(4401)
            return await watching
        finally:
            watching.cancel()
            stopping.cancel()
            await asyncio.gather(watching, stopping, return_exceptions=True)
