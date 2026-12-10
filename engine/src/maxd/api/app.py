"""FastAPI application factory."""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from maxd import __version__
from maxd.api.auth import require_device_token
from maxd.api.sse import format_sse_event
from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.live import BrowserLiveHub, LiveSubscription
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    Provider,
    TextDelta,
)
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore

logger = logging.getLogger(__name__)

API_VERSION = 1
POLL_INTERVAL_SECONDS = 0.05


class CreateConversationBody(BaseModel):
    """Body of ``POST /v1/conversations``."""

    title: str | None = None


class CreateMessageBody(BaseModel):
    """Body of ``POST /v1/conversations/{id}/messages``."""

    text: str = Field(min_length=1)


def _parse_last_event_id(request: Request) -> int:
    """Read the resume offset from ``Last-Event-ID``; 0 when absent."""
    raw = request.headers.get("last-event-id", "")
    if not raw:
        return 0
    try:
        return max(int(raw), 0)
    except ValueError:
        return 0


async def _execute_run(
    database_path: Path,
    provider: Provider | None,
    run_id: str,
    conversation_id: str,
    history: list[ChatMessage],
) -> None:
    """Drive one run: persist every provider event, then finish the run.

    Without a provider the run fails at once with an ``unavailable`` error
    event. The assistant message is stored only after a ``done`` event, from
    the joined text deltas.
    """
    run_store = RunStore(database_path)
    conversation_store = ConversationStore(database_path)
    if provider is None:
        run_store.append_event(
            run_id, Error(code="unavailable", message="no provider is configured")
        )
        run_store.finish_run(run_id, "error")
        return
    text_parts: list[str] = []
    terminal = False
    try:
        async for event in provider.stream(history):
            run_store.append_event(run_id, event)
            if isinstance(event, TextDelta):
                text_parts.append(event.text)
            elif isinstance(event, Done):
                terminal = True
                if text_parts:
                    conversation_store.add_message(
                        conversation_id, "assistant", "".join(text_parts)
                    )
                run_store.finish_run(run_id, "done")
                break
            elif isinstance(event, Error):
                terminal = True
                run_store.finish_run(run_id, "error")
                break
    except Exception:
        logger.exception("run_failed", extra={"run_id": run_id})
        run_store.append_event(run_id, Error(code="transient", message="provider failed"))
        run_store.finish_run(run_id, "error")
        return
    if not terminal:
        run_store.append_event(
            run_id,
            Error(
                code="transient",
                message="provider stream ended without a terminal event",
            ),
        )
        run_store.finish_run(run_id, "error")


async def _stream_run_events(
    database_path: Path, run_id: str, last_event_id: int
) -> AsyncIterator[str]:
    """Yield persisted events after ``last_event_id``, then new ones live.

    The stream ends after the run's ``done`` or ``error`` event. Because
    events are persisted before they are sent, resuming from an id replays
    exactly the events after it, with no gaps and no repeats.
    """
    run_store = RunStore(database_path)
    sent_id = last_event_id
    while True:
        for event in run_store.list_events(run_id, sent_id):
            yield format_sse_event(event.id, event.data)
            sent_id = event.id
            if event.type in ("done", "error"):
                return
        run = run_store.get_run(run_id)
        if run is not None and run.status in ("done", "error"):
            return
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


def _register_conversation_routes(
    protected: APIRouter, conversation_store: ConversationStore
) -> None:
    """Register conversation and message-listing routes."""

    @protected.post("/v1/conversations", status_code=201)
    def create_conversation(body: CreateConversationBody) -> dict[str, str | None]:
        conversation = conversation_store.create_conversation(body.title)
        return {
            "id": conversation.id,
            "title": conversation.title,
            "created_at": conversation.created_at,
        }

    @protected.get("/v1/conversations")
    def list_conversations() -> list[dict[str, str | None]]:
        return [
            {
                "id": conversation.id,
                "title": conversation.title,
                "created_at": conversation.created_at,
            }
            for conversation in conversation_store.list_conversations()
        ]

    @protected.get("/v1/conversations/{conversation_id}/messages")
    def list_messages(conversation_id: str) -> list[dict[str, str]]:
        if conversation_store.get_conversation(conversation_id) is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return [
            {
                "id": message.id,
                "conversation_id": message.conversation_id,
                "role": message.role,
                "text": message.text,
                "created_at": message.created_at,
            }
            for message in conversation_store.list_messages(conversation_id)
        ]


def _register_message_route(
    protected: APIRouter,
    conversation_store: ConversationStore,
    run_store: RunStore,
    settings: Settings,
) -> None:
    """Register the route that starts a run from a user message."""

    @protected.post("/v1/conversations/{conversation_id}/messages", status_code=201)
    async def create_message(
        conversation_id: str, body: CreateMessageBody, request: Request
    ) -> dict[str, str]:
        if conversation_store.get_conversation(conversation_id) is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        conversation_store.add_message(conversation_id, "user", body.text)
        history = [
            ChatMessage(role=message.role, text=message.text)
            for message in conversation_store.list_messages(conversation_id)
        ]
        run = run_store.create_run(conversation_id)
        active_provider = cast("Provider | None", request.app.state.provider)
        task = asyncio.create_task(
            _execute_run(
                settings.database_path,
                active_provider,
                run.id,
                conversation_id,
                history,
            )
        )
        tasks = cast("set[asyncio.Task[None]]", request.app.state.run_tasks)
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return {"run_id": run.id}


def _register_run_events_route(
    protected: APIRouter, run_store: RunStore, settings: Settings
) -> None:
    """Register the resumable SSE route for run events."""

    @protected.get("/v1/runs/{run_id}/events")
    async def run_events(run_id: str, request: Request) -> StreamingResponse:
        if run_store.get_run(run_id) is None:
            raise HTTPException(status_code=404, detail="run not found")
        return StreamingResponse(
            _stream_run_events(settings.database_path, run_id, _parse_last_event_id(request)),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )


def _live_dimension(message: dict[str, object], name: str, default: int) -> int | None:
    value = message.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


async def _send_live_frames(
    websocket: WebSocket, subscription: LiveSubscription, send_lock: asyncio.Lock
) -> None:
    """Forward newest frames to one watcher until cancelled or disconnected."""
    try:
        while True:
            frame = await subscription.get()
            async with send_lock:
                await websocket.send_bytes(frame)
    except (RuntimeError, WebSocketDisconnect):
        return


def _register_live_route(app: FastAPI, token_store: DeviceTokenStore, hub: BrowserLiveHub) -> None:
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

        async def stop_watching() -> None:
            nonlocal subscription, sender
            if sender is not None:
                sender.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await sender
                sender = None
            if subscription is not None:
                await hub.unsubscribe(subscription)
                subscription = None

        try:
            try:
                first = await asyncio.wait_for(websocket.receive_text(), timeout=10)
                auth = cast(object, json.loads(first))
            except (TimeoutError, ValueError, WebSocketDisconnect):
                await websocket.close(code=4401)
                return
            token = cast(dict[str, object], auth).get("token") if isinstance(auth, dict) else None
            if not isinstance(token, str) or not token_store.verify(token):
                await websocket.close(code=4401)
                return
            while True:
                raw = await websocket.receive_text()
                try:
                    message = cast(object, json.loads(raw))
                except ValueError:
                    message = None
                if not isinstance(message, dict):
                    async with send_lock:
                        await websocket.send_text('{"error": "expected a JSON object"}')
                    continue
                fields = cast(dict[str, object], message)
                if fields.get("stop") is True:
                    await stop_watching()
                    continue
                if fields.get("watch") != "browser":
                    async with send_lock:
                        await websocket.send_text('{"error": "expected watch browser or stop"}')
                    continue
                max_width = _live_dimension(fields, "max_width", 1280)
                max_height = _live_dimension(fields, "max_height", 800)
                if max_width is None or max_height is None:
                    async with send_lock:
                        await websocket.send_text(
                            '{"error": "max_width and max_height must be positive integers"}'
                        )
                    continue
                await stop_watching()
                subscription = await hub.subscribe(max_width, max_height)
                sender = asyncio.create_task(_send_live_frames(websocket, subscription, send_lock))
        except WebSocketDisconnect:
            pass
        finally:
            await stop_watching()


def create_app(
    settings: Settings,
    provider: Provider | None,
    browser_session: ChromeSession | None = None,
) -> FastAPI:
    """Create the engine API app.

    Add every route except ``GET /v1/health`` to the protected router so the
    device-token dependency always applies. ``provider`` is the model
    provider for runs, or ``None`` when none is configured yet.
    """
    token_store = DeviceTokenStore(settings.database_path)
    token_store.initialize()
    conversation_store = ConversationStore(settings.database_path)
    conversation_store.initialize()
    run_store = RunStore(settings.database_path)
    run_store.initialize()

    app = FastAPI(
        title="Max engine",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.token_store = token_store
    app.state.provider = provider
    session = browser_session or ChromeSession(BrowserConfig.from_settings(settings))
    app.state.browser_session = session
    live_hub = BrowserLiveHub(session)
    app.state.live_browser = live_hub
    run_tasks: set[asyncio.Task[None]] = set()
    app.state.run_tasks = run_tasks

    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    protected = APIRouter(dependencies=[Depends(require_device_token)])

    @protected.get("/v1/version")
    def version() -> dict[str, int | str]:
        return {"api_version": API_VERSION, "engine_version": __version__}

    _register_conversation_routes(protected, conversation_store)
    _register_message_route(protected, conversation_store, run_store, settings)
    _register_run_events_route(protected, run_store, settings)
    _register_live_route(app, token_store, live_hub)

    app.include_router(protected)
    logger.info("app_created", extra={"data_dir": str(settings.data_dir)})
    return app
