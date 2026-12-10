"""``GET /v1/live``: the binary live-view WebSocket."""

import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass, field
from typing import cast

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from maxd.live import BrowserLiveHub, LiveSubscription, LiveSubscriptionClosed
from maxd.live.control import DesktopAck, KeyFrame, Stop, Watch, parse_control
from maxd.live.desktop import DesktopLiveHub, DesktopSubscription
from maxd.live.desktop_capture import DesktopLiveError
from maxd.live.frames import StreamKind
from maxd.pairing.sessions import DeviceSessions

# The browser could not start (or died and could not restart): the watcher
# gets a JSON error, then the socket closes with this code instead of 1011.
BROWSER_UNAVAILABLE_CODE = 4500

logger = logging.getLogger(__name__)


DESKTOP_UNAVAILABLE_CODE = 4501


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
) -> None:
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
                frame = await subscription.get()
                async with send_lock:
                    await websocket.send_bytes(frame)
    except DesktopLiveError as error:
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            async with send_lock:
                await _desktop_error(websocket, error)
    except LiveSubscriptionClosed as closed:
        if closed.error is None:
            return
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            async with send_lock:
                await websocket.send_text(json.dumps({"error": closed.error}))
                await websocket.close(code=BROWSER_UNAVAILABLE_CODE)
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("live_sender_failed")
        await _close_failed_sender(websocket, subscription, send_lock)


async def _close_failed_sender(
    websocket: WebSocket,
    subscription: LiveSubscription | DesktopSubscription,
    send_lock: asyncio.Lock,
) -> None:
    try:
        async with asyncio.timeout(1), send_lock:
            if isinstance(subscription, DesktopSubscription):
                await _desktop_error(
                    websocket, DesktopLiveError("desktop_unavailable", "Desktop is unavailable.")
                )
            else:
                await websocket.close(code=1011)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("live_sender_close_failed")


async def _authenticate_live(websocket: WebSocket, sessions: DeviceSessions) -> int | None:
    """Read the first message as ``{"token": ...}``; close with 4401 unless it is valid."""
    try:
        auth = await asyncio.wait_for(_receive_object(websocket), timeout=10)
    except TimeoutError:
        auth = None
    token = auth.get("token") if auth is not None else None
    device = sessions.store.lookup(token) if isinstance(token, str) else None
    if device is not None and device.pending_until is None:
        sessions.authenticated(device, sessions.now())
        return device.id
    await websocket.close(code=4401)
    return None


async def _desktop_error(websocket: WebSocket, error: DesktopLiveError) -> None:
    await websocket.send_json({"code": error.code, "error": str(error)})
    await websocket.close(code=DESKTOP_UNAVAILABLE_CODE)


@dataclass(slots=True)
class _Viewer:
    browser: BrowserLiveHub
    desktop: DesktopLiveHub
    subscription: LiveSubscription | DesktopSubscription | None = None
    sender: asyncio.Task[None] | None = None
    ended: asyncio.Event = field(default_factory=asyncio.Event)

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

    async def start(self, watch: Watch, websocket: WebSocket, lock: asyncio.Lock) -> None:
        await self.stop()
        try:
            if watch.kind is StreamKind.DESKTOP:
                self.subscription = await self.desktop.subscribe(watch.width, watch.height)
            else:
                self.subscription = await self.browser.subscribe(watch.width, watch.height)
        except DesktopLiveError as error:
            await _desktop_error(websocket, error)
            return
        except Exception:
            logger.exception("live_subscribe_failed")
            if watch.kind is StreamKind.DESKTOP:
                await _desktop_error(
                    websocket, DesktopLiveError("desktop_unavailable", "Desktop is unavailable.")
                )
            else:
                await websocket.send_json({"error": "browser unavailable"})
                await websocket.close(code=BROWSER_UNAVAILABLE_CODE)
            return
        self.sender = asyncio.create_task(self._send(websocket, self.subscription, lock))

    async def _send(
        self,
        websocket: WebSocket,
        watched: LiveSubscription | DesktopSubscription,
        send_lock: asyncio.Lock,
    ) -> None:
        await _send_live_frames(websocket, watched, send_lock, self.desktop)
        self.ended.set()


async def _acknowledge(
    viewer: _Viewer, sequence: object, websocket: WebSocket, send_lock: asyncio.Lock
) -> bool:
    watched = viewer.subscription
    if isinstance(watched, DesktopSubscription):
        valid, request_key = watched.acknowledge(sequence)
        if valid:
            if request_key:
                viewer.desktop.request_key(watched)
            return True
    else:
        logger.warning("desktop_ack_without_watch")
    await viewer.stop()
    async with send_lock:
        await websocket.close(code=1008)
    return False


async def _controls(websocket: WebSocket, viewer: _Viewer, send_lock: asyncio.Lock) -> None:
    try:
        while True:
            fields = await _receive_object(websocket)
            command = parse_control(fields) if fields is not None else "expected a JSON object"
            match command:
                case DesktopAck(sequence):
                    if not await _acknowledge(viewer, sequence, websocket, send_lock):
                        return
                case Stop():
                    await viewer.stop()
                case KeyFrame() if isinstance(viewer.subscription, DesktopSubscription):
                    viewer.desktop.request_key(viewer.subscription)
                case KeyFrame():
                    async with send_lock:
                        await websocket.send_json({"error": "desktop is not being watched"})
                case Watch():
                    await viewer.start(command, websocket, send_lock)
                    if viewer.sender is None:
                        return
                case str():
                    async with send_lock:
                        await websocket.send_json({"error": command})
    except WebSocketDisconnect:
        pass


async def _watch(websocket: WebSocket, browser: BrowserLiveHub, desktop: DesktopLiveHub) -> None:
    viewer = _Viewer(browser, desktop)
    reading = asyncio.create_task(_controls(websocket, viewer, asyncio.Lock()))
    ended = asyncio.create_task(viewer.ended.wait())
    try:
        await asyncio.wait((reading, ended), return_when=asyncio.FIRST_COMPLETED)
        if reading.done():
            await reading
    finally:
        reading.cancel()
        ended.cancel()
        await asyncio.gather(reading, ended, return_exceptions=True)
        await viewer.stop()


def register_live_route(
    app: FastAPI, sessions: DeviceSessions, hub: BrowserLiveHub, desktop: DesktopLiveHub
) -> None:
    """Register the device-authenticated binary live-view WebSocket."""

    @app.websocket("/v1/live")
    async def live(websocket: WebSocket) -> None:
        await websocket.accept()
        try:
            device_id = await _authenticate_live(websocket, sessions)
        except WebSocketDisconnect:
            return
        if device_id is None:
            return
        with sessions.watch(device_id) as revoked:
            watching = asyncio.create_task(_watch(websocket, hub, desktop))
            stopping = asyncio.create_task(revoked.wait())
            try:
                await asyncio.wait((watching, stopping), return_when=asyncio.FIRST_COMPLETED)
                if revoked.is_set():
                    watching.cancel()
                    await asyncio.gather(watching, return_exceptions=True)
                    with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                        await websocket.close(code=4401)
                else:
                    await watching
            finally:
                watching.cancel()
                stopping.cancel()
                await asyncio.gather(watching, stopping, return_exceptions=True)
