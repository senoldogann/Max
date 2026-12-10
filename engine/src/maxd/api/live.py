"""``GET /v1/live``: the binary live-view WebSocket."""

import asyncio
import contextlib
import json
import logging
from typing import cast

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from maxd.live import BrowserLiveHub, LiveSubscription, LiveSubscriptionClosed
from maxd.store import DeviceTokenStore

# The browser could not start (or died and could not restart): the watcher
# gets a JSON error, then the socket closes with this code instead of 1011.
BROWSER_UNAVAILABLE_CODE = 4500

logger = logging.getLogger(__name__)


def _live_dimension(message: dict[str, object], name: str, default: int) -> int | None:
    value = message.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _watch_size(fields: dict[str, object]) -> tuple[int, int] | str:
    """The ``(max_width, max_height)`` a watch message asks for, or the error to send."""
    if fields.get("watch") != "browser":
        return "expected watch browser or stop"
    max_width = _live_dimension(fields, "max_width", 1280)
    max_height = _live_dimension(fields, "max_height", 800)
    if max_width is None or max_height is None:
        return "max_width and max_height must be positive integers"
    return max_width, max_height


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
    websocket: WebSocket, subscription: LiveSubscription, send_lock: asyncio.Lock
) -> None:
    """Forward newest frames to one watcher until cancelled or disconnected."""
    try:
        while True:
            frame = await subscription.get()
            async with send_lock:
                await websocket.send_bytes(frame)
    except LiveSubscriptionClosed as closed:
        if closed.error is None:
            return
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            async with send_lock:
                await websocket.send_text(json.dumps({"error": closed.error}))
                await websocket.close(code=BROWSER_UNAVAILABLE_CODE)
    except (RuntimeError, WebSocketDisconnect):
        return


async def _authenticate_live(websocket: WebSocket, token_store: DeviceTokenStore) -> bool:
    """Read the first message as ``{"token": ...}``; close with 4401 unless it is valid."""
    try:
        auth = await asyncio.wait_for(_receive_object(websocket), timeout=10)
    except TimeoutError:
        auth = None
    token = auth.get("token") if auth is not None else None
    if isinstance(token, str) and token_store.verify(token):
        return True
    await websocket.close(code=4401)
    return False


def register_live_route(app: FastAPI, token_store: DeviceTokenStore, hub: BrowserLiveHub) -> None:
    """Register ``GET /v1/live``, the binary live-view WebSocket.

    Browsers cannot set headers on a WebSocket, so the device token travels
    as the first message instead of in a header or the query string (where
    it would land in access logs): connect, send ``{"token": "..."}``, then
    ``{"watch": "browser", "max_width": 1280, "max_height": 800}``. Binary
    messages are live frames (see ``maxd.live.frames``). Send
    ``{"stop": true}`` to stop watching; capture stops when the last
    watcher stops or disconnects.
    """

    @app.websocket("/v1/live")
    async def live(websocket: WebSocket) -> None:
        await websocket.accept()
        send_lock = asyncio.Lock()
        subscription: LiveSubscription | None = None
        sender: asyncio.Task[None] | None = None

        async def send_error(text: str) -> None:
            async with send_lock:
                await websocket.send_text(json.dumps({"error": text}))

        async def stop_watching() -> None:
            nonlocal subscription, sender
            task, sender = sender, None
            watched, subscription = subscription, None
            try:
                if task is not None:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
            finally:
                if watched is not None:
                    await hub.unsubscribe(watched)

        try:
            if not await _authenticate_live(websocket, token_store):
                return
            while True:
                fields = await _receive_object(websocket)
                if fields is None:
                    await send_error("expected a JSON object")
                    continue
                if fields.get("stop") is True:
                    await stop_watching()
                    continue
                size = _watch_size(fields)
                if isinstance(size, str):
                    await send_error(size)
                    continue
                await stop_watching()
                try:
                    subscription = await hub.subscribe(*size)
                except Exception:
                    # Chrome cannot start: a JSON error and a 4xxx close,
                    # not an unhandled 1011.
                    logger.exception("live_subscribe_failed")
                    await send_error("browser unavailable")
                    await websocket.close(code=BROWSER_UNAVAILABLE_CODE)
                    return
                sender = asyncio.create_task(_send_live_frames(websocket, subscription, send_lock))
        except WebSocketDisconnect:
            pass
        finally:
            await stop_watching()
