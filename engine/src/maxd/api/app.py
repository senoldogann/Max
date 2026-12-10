"""FastAPI application factory."""

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import EventSourceResponse
from fastapi.sse import ServerSentEvent
from pydantic import BaseModel, Field

from maxd import __version__
from maxd.agent.tools.mcp_server import MCP_PATH, MEMORY_MCP_PATH, LocalMcp
from maxd.api.activity import register_activity
from maxd.api.approvals import register_approvals
from maxd.api.auth import device_sessions, require_device_token
from maxd.api.conversations import register_conversations
from maxd.api.devices import register_push_token
from maxd.api.feed import register_feed
from maxd.api.goals import register_goals, register_schedules
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.ideas import register_ideas
from maxd.api.lifespan import engine_lifespan
from maxd.api.listeners import McpTransportRoute
from maxd.api.live import register_live_route
from maxd.api.memory import register_memory
from maxd.api.pairing import register_devices, register_exchange, register_local_pairing
from maxd.api.permissions import register_permissions
from maxd.api.responses import (
    ActiveRunOut,
    CreatedRun,
    HealthOut,
    RunEventOut,
    StoppedRunsOut,
    VersionOut,
    run_event_from_json,
)
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.settings import RestartSignal, register_settings
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import BrowserService
from maxd.desktop.screen import require_desktop_ready
from maxd.ideas.store import IdeaStore
from maxd.live import BrowserLiveHub
from maxd.live.desktop import desktop_hub
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.consolidation import PROMPT, TITLE, MemoryConsolidation
from maxd.pairing.sessions import DeviceSessions
from maxd.pairing.state import Pairing
from maxd.providers.base import Provider
from maxd.recovery import recover_interrupted_runs
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.activity import ActivityStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import GoalStore, ScheduleStore
from maxd.store.run_queue import latest_finished_for_prompt

logger = logging.getLogger(__name__)

API_VERSION = 1
POLL_INTERVAL_SECONDS = 0.05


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


async def _stream_run_events(
    database_path: Path, run_id: str, last_event_id: int, revoked: asyncio.Event
) -> AsyncIterator[tuple[int, RunEventOut]]:
    """Yield persisted events after ``last_event_id``, then new ones live.

    The stream ends after the run's ``done`` or ``error`` event. Because
    events are persisted before they are sent, resuming from an id replays
    exactly the events after it, with no gaps and no repeats.
    """
    run_store = RunStore(database_path)
    sent_id = last_event_id
    while not revoked.is_set():
        for event in run_store.list_events(run_id, sent_id):
            if revoked.is_set():
                return
            yield event.id, run_event_from_json(event.data)
            sent_id = event.id
            if event.type in ("done", "error"):
                return
        run = run_store.get_run(run_id)
        if run is not None and run.status in ("done", "error"):
            return
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


def _register_message_route(protected: APIRouter, launcher: RunLauncher) -> None:
    @protected.post("/v1/conversations/{conversation_id}/messages", status_code=201)
    async def create_message(conversation_id: str, body: CreateMessageBody) -> CreatedRun:
        run_id = launcher.interactive(conversation_id, body.text)
        if run_id is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return CreatedRun(run_id=run_id)


def _register_run_stop_routes(
    protected: APIRouter, launcher: RunLauncher, run_store: RunStore
) -> None:
    """Register the active-runs list and the stop and kill-switch routes."""

    @protected.get("/v1/runs/active")
    def list_active_runs() -> list[ActiveRunOut]:
        return [
            ActiveRunOut(
                id=run.id,
                conversation_id=run.conversation_id,
                schedule_id=run.schedule_id,
                created_at=run.created_at,
            )
            for run in run_store.list_in_flight()
        ]

    @protected.post("/v1/runs/stop")
    async def stop_all_runs() -> StoppedRunsOut:
        return StoppedRunsOut(stopped=await launcher.stop_all())

    @protected.post("/v1/runs/{run_id}/stop", status_code=204)
    async def stop_run(run_id: str) -> Response:
        outcome = await launcher.stop(run_id)
        if outcome == "unknown":
            raise HTTPException(status_code=404, detail="run not found")
        if outcome == "finished":
            raise HTTPException(status_code=409, detail="This run has already finished.")
        return Response(status_code=204)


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
        request: Request,
        run_id: str,
        last_event_id: Annotated[int, Depends(_resolve_resume)],
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> AsyncIterator[ServerSentEvent]:
        with device_sessions(request).watch(device_id) as revoked:
            async for event_id, event in _stream_run_events(
                settings.database_path, run_id, last_event_id, revoked
            ):
                yield ServerSentEvent(data=event, event=event.type, id=str(event_id))


def create_app(settings: Settings, provider: Provider | None) -> FastAPI:
    """Create the engine API app.

    Add every route except ``GET /v1/health`` to the protected router so the
    device-token dependency always applies. ``provider`` is the model
    provider for runs, or ``None`` when none is configured yet.
    """
    browser = BrowserService(BrowserConfig.from_settings(settings))
    return _create_app(settings, provider, browser, None, None, None)


def create_app_with_browser(
    settings: Settings, provider: Provider | None, browser: BrowserService
) -> FastAPI:
    """Create the engine API on a given browser service (tests and benches pick its config)."""
    return _create_app(settings, provider, browser, None, None, None)


def create_app_with_mcp(settings: Settings, provider: Provider, mcp: LocalMcp) -> FastAPI:
    """Create the engine API and its process-local tools endpoint."""
    return _create_app(settings, provider, mcp.browser, mcp, None, None)


def create_app_with_approvals(
    settings: Settings, provider: Provider, mcp: LocalMcp, broker: ApprovalBroker
) -> FastAPI:
    """Create the local tool app, sharing one broker between its gate and device routes."""
    return _create_app(settings, provider, mcp.browser, mcp, broker, None)


@dataclass(frozen=True, slots=True)
class MemoryMaintenance:
    """The memory tidy state and its own tool endpoint, whose run tokens open nothing else."""

    state: MemoryConsolidation
    mcp: LocalMcp


def create_app_with_maintenance(
    settings: Settings,
    provider: Provider,
    mcp: LocalMcp,
    broker: ApprovalBroker,
    memory: MemoryMaintenance,
) -> FastAPI:
    """Create the local tool app plus the restricted endpoint for memory tidy runs."""
    if memory.mcp.tokens is mcp.tokens:
        raise ValueError("The memory tidy endpoint needs its own run tokens.")
    return _create_app(settings, provider, mcp.browser, mcp, broker, memory)


def _start_memory_maintenance(
    settings: Settings, launcher: RunLauncher, memory: MemoryMaintenance
) -> None:
    """Let memory changes launch tidy runs that lease tokens from the tidy endpoint only."""
    tidy = RunToolAccess(f"http://127.0.0.1:{settings.port}{MEMORY_MCP_PATH}", memory.mcp.tokens)
    memory.state.start_with(
        lambda snapshot: launcher.consolidate(tidy, snapshot),
        latest_finished_for_prompt(settings.database_path, TITLE, PROMPT),
    )


def _create_app(
    settings: Settings,
    provider: Provider | None,
    browser: BrowserService,
    mcp: LocalMcp | None,
    broker: ApprovalBroker | None,
    memory: MemoryMaintenance | None,
) -> FastAPI:
    live_hub = BrowserLiveHub(browser.session)
    desktop = desktop_hub()

    # Startup: seed SOUL.md and MEMORY.md from defaults/ when missing. A
    # missing template fails here, before the app serves anything.
    files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    token_store = DeviceTokenStore(settings.database_path)
    token_store.initialize()
    conversation_store = ConversationStore(settings.database_path)
    conversation_store.initialize()
    run_store = RunStore(settings.database_path)
    run_store.initialize()
    # A crash leaves runs in flight; end them before this process serves a
    # request or the scheduler starts, so no client waits on an event that
    # will never arrive.
    recover_interrupted_runs(run_store, logger)
    schedules = ScheduleStore(settings.database_path)
    schedules_changed = asyncio.Event()
    clock = SystemClock()
    pairing = Pairing(
        token_store,
        clock.now,
        code_seconds=settings.pairing_code_seconds,
        confirm_seconds=settings.pairing_confirm_seconds,
    )
    sessions = DeviceSessions(token_store, clock.now)
    access = (
        RunToolAccess(f"http://127.0.0.1:{settings.port}{MCP_PATH}", mcp.tokens) if mcp else None
    )
    approval_broker = broker or ApprovalBroker(
        ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS
    )
    launcher = RunLauncher(settings, provider, require_desktop_ready, access, approval_broker)
    goals = GoalStore(settings.database_path)
    ideas = IdeaGeneration(
        IdeaStore(settings.data_dir / "ideas.json"), files, goals, launcher, clock
    )
    if memory is not None:
        _start_memory_maintenance(settings, launcher, memory)
    mcps = tuple(server for server in (mcp, memory.mcp if memory else None) if server)

    app = FastAPI(
        title="Max engine",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=engine_lifespan(
            browser,
            live_hub,
            mcps,
            schedules,
            launcher,
            clock,
            schedules_changed,
            ideas,
            pairing,
            desktop,
        ),
    )
    tailnet = FastAPI(title="Max tailnet API", docs_url=None, redoc_url=None, openapi_url=None)
    tailnet.state.device_sessions = sessions
    app.state.device_sessions = sessions
    app.state.tailnet_app = tailnet
    app.state.browser = browser
    if mcp is not None:
        app.router.routes.append(McpTransportRoute(MCP_PATH, endpoint=mcp))
    if memory is not None:
        app.router.routes.append(McpTransportRoute(MEMORY_MCP_PATH, endpoint=memory.mcp))
    app.state.settings = settings
    restart = RestartSignal()
    app.state.restart_signal = restart
    app.state.token_store = token_store
    app.state.provider = provider
    app.state.live_browser = live_hub
    app.state.desktop_live = desktop
    app.state.run_tasks = launcher.tasks

    public = APIRouter()

    @public.get("/v1/health")
    def health() -> HealthOut:
        return HealthOut(status="ok")

    protected = APIRouter(dependencies=[Depends(require_device_token)])

    @protected.get("/v1/version")
    def version() -> VersionOut:
        return VersionOut(api_version=API_VERSION, engine_version=__version__)

    register_conversations(protected, conversation_store, run_store)
    _register_message_route(protected, launcher)
    _register_run_events_route(protected, run_store, settings)
    _register_run_stop_routes(protected, launcher, run_store)
    register_live_route(app, sessions, live_hub, desktop)
    register_live_route(tailnet, sessions, live_hub, desktop)
    register_approvals(protected, approval_broker)
    register_goals(protected, goals)
    register_schedules(protected, schedules, schedules_changed, clock)
    register_activity(protected, ActivityStore(settings.database_path))
    register_feed(protected, settings.database_path)
    register_ideas(protected, ideas, schedules, schedules_changed)
    register_memory(protected, files)
    register_permissions(protected)
    register_push_token(protected, token_store)

    register_devices(protected, sessions, pairing)
    for surface in (app, tailnet):
        surface.include_router(public)
        surface.include_router(protected)
    register_local_pairing(app.router, pairing, settings.public_url)
    register_settings(app.router, settings, run_store, restart)
    register_exchange(app.router, pairing, False)
    register_exchange(tailnet.router, pairing, True)
    logger.info("app_created", extra={"data_dir": str(settings.data_dir)})
    return app
