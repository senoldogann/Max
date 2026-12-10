"""FastAPI application factory."""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, cast

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import EventSourceResponse
from fastapi.sse import ServerSentEvent
from pydantic import BaseModel, Field
from starlette.routing import Route

from maxd import __version__
from maxd.agent.prompt import BASE_SYSTEM_PROMPT, build_system_prompt
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.api.auth import require_device_token
from maxd.api.goals import register_goals, register_schedules
from maxd.api.live import register_live_route
from maxd.api.responses import (
    ConversationOut,
    CreatedRun,
    HealthOut,
    MessageOut,
    RunEventOut,
    VersionOut,
    run_event_from_json,
)
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import BrowserService
from maxd.live import BrowserLiveHub
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    Provider,
    TextDelta,
)
from maxd.recovery import recover_interrupted_runs
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.goals import GoalStore, ScheduleStore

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
    """Read the resume offset from ``Last-Event-ID``; 0 when absent.

    A present header that is not a non-negative integer is a client error:
    silently resuming from 0 would replay events the client already saw.
    """
    raw = request.headers.get("last-event-id", "")
    if not raw:
        return 0
    try:
        value = int(raw)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Last-Event-ID must be a non-negative integer",
        ) from None
    if value < 0:
        raise HTTPException(
            status_code=400,
            detail="Last-Event-ID must be a non-negative integer",
        )
    return value


async def _execute_run(
    database_path: Path,
    data_dir: Path,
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
        # Read per run: the owner may edit SOUL.md or MEMORY.md while maxd runs.
        contents = MemoryFiles(data_dir, DEFAULT_TEMPLATES_DIR).read()
        system_prompt = build_system_prompt(BASE_SYSTEM_PROMPT, contents.soul, contents.memory)
        async for event in provider.stream(history, system_prompt):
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
) -> AsyncIterator[tuple[int, RunEventOut]]:
    """Yield persisted events after ``last_event_id``, then new ones live.

    The stream ends after the run's ``done`` or ``error`` event. Because
    events are persisted before they are sent, resuming from an id replays
    exactly the events after it, with no gaps and no repeats.
    """
    run_store = RunStore(database_path)
    sent_id = last_event_id
    while True:
        for event in run_store.list_events(run_id, sent_id):
            yield event.id, run_event_from_json(event.data)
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
    def create_conversation(body: CreateConversationBody) -> ConversationOut:
        conversation = conversation_store.create_conversation(body.title)
        return ConversationOut(
            id=conversation.id,
            title=conversation.title,
            created_at=conversation.created_at,
        )

    @protected.get("/v1/conversations")
    def list_conversations() -> list[ConversationOut]:
        return [
            ConversationOut(
                id=conversation.id,
                title=conversation.title,
                created_at=conversation.created_at,
            )
            for conversation in conversation_store.list_conversations()
        ]

    @protected.get("/v1/conversations/{conversation_id}/messages")
    def list_messages(conversation_id: str) -> list[MessageOut]:
        if conversation_store.get_conversation(conversation_id) is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return [
            MessageOut(
                id=message.id,
                conversation_id=message.conversation_id,
                role=message.role,
                text=message.text,
                created_at=message.created_at,
            )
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
    ) -> CreatedRun:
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
                settings.data_dir,
                active_provider,
                run.id,
                conversation_id,
                history,
            )
        )
        tasks = cast("set[asyncio.Task[None]]", request.app.state.run_tasks)
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return CreatedRun(run_id=run.id)


def _register_run_events_route(
    protected: APIRouter, run_store: RunStore, settings: Settings
) -> None:
    """Register the resumable SSE route for run events."""

    def _resolve_resume(request: Request, run_id: str) -> int:
        """Resolve the run and resume offset before streaming starts.

        A dependency, so a missing run or an invalid ``Last-Event-ID``
        fails with a plain error response instead of a broken stream: the
        generator endpoint below only starts iterating once this returns.
        """
        if run_store.get_run(run_id) is None:
            raise HTTPException(status_code=404, detail="run not found")
        return _parse_last_event_id(request)

    @protected.get(
        "/v1/runs/{run_id}/events",
        response_class=EventSourceResponse,
        responses={
            200: {
                "model": RunEventOut,
                "description": (
                    "Run events as server-sent events. Each frame's data is "
                    "one RunEventOut, discriminated on ``type``; the frame "
                    "id is the event's monotonic id, so a dropped connection "
                    "resumes from ``Last-Event-ID``."
                ),
            },
            400: {
                "description": "Last-Event-ID is not a non-negative integer.",
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "properties": {"detail": {"type": "string"}},
                        }
                    }
                },
            },
        },
    )
    async def run_events(
        run_id: str, last_event_id: Annotated[int, Depends(_resolve_resume)]
    ) -> AsyncIterator[ServerSentEvent]:
        async for event_id, event in _stream_run_events(
            settings.database_path, run_id, last_event_id
        ):
            yield ServerSentEvent(data=event, event=event.type, id=str(event_id))


def create_app(settings: Settings, provider: Provider | None) -> FastAPI:
    """Create the engine API app.

    Add every route except ``GET /v1/health`` to the protected router so the
    device-token dependency always applies. ``provider`` is the model
    provider for runs, or ``None`` when none is configured yet.
    """
    browser = BrowserService(BrowserConfig.from_settings(settings))
    return _create_app(settings, provider, browser, None)


def create_app_with_browser(
    settings: Settings, provider: Provider | None, browser: BrowserService
) -> FastAPI:
    """Create the engine API on a given browser service (tests and benches pick its config)."""
    return _create_app(settings, provider, browser, None)


def create_app_with_mcp(settings: Settings, provider: Provider, mcp: LocalMcp) -> FastAPI:
    """Create the engine API and its process-local tools endpoint."""
    return _create_app(settings, provider, mcp.browser, mcp)


def _create_app(
    settings: Settings,
    provider: Provider | None,
    browser: BrowserService,
    mcp: LocalMcp | None,
) -> FastAPI:
    live_hub = BrowserLiveHub(browser.session)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        try:
            if mcp is None:
                yield
            else:
                async with mcp.sessions.run():
                    yield
        finally:
            # Capture detaches from the shared session before it closes.
            await live_hub.close()
            await browser.close()

    # Startup: seed SOUL.md and MEMORY.md from defaults/ when missing. A
    # missing template fails here, before the app serves anything.
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    token_store = DeviceTokenStore(settings.database_path)
    token_store.initialize()
    conversation_store = ConversationStore(settings.database_path)
    conversation_store.initialize()
    run_store = RunStore(settings.database_path)
    run_store.initialize()
    # A crash leaves runs in flight; end them before this process serves a
    # request, so no client waits on an event that will never arrive.
    recover_interrupted_runs(run_store, logger)

    app = FastAPI(
        title="Max engine",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.browser = browser
    if mcp is not None:
        app.router.routes.append(Route(MCP_PATH, endpoint=mcp))
    app.state.settings = settings
    app.state.token_store = token_store
    app.state.provider = provider
    app.state.live_browser = live_hub
    run_tasks: set[asyncio.Task[None]] = set()
    app.state.run_tasks = run_tasks

    @app.get("/v1/health")
    def health() -> HealthOut:
        return HealthOut(status="ok")

    protected = APIRouter(dependencies=[Depends(require_device_token)])

    @protected.get("/v1/version")
    def version() -> VersionOut:
        return VersionOut(api_version=API_VERSION, engine_version=__version__)

    _register_conversation_routes(protected, conversation_store)
    _register_message_route(protected, conversation_store, run_store, settings)
    _register_run_events_route(protected, run_store, settings)
    register_live_route(app, token_store, live_hub)
    register_goals(protected, GoalStore(settings.database_path))
    register_schedules(protected, ScheduleStore(settings.database_path))

    app.include_router(protected)
    logger.info("app_created", extra={"data_dir": str(settings.data_dir)})
    return app
