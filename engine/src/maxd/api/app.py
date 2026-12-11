"""FastAPI application factory."""

import asyncio
import logging
from dataclasses import dataclass
from typing import cast

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Response
from pydantic import UUID4, BaseModel, Field

from maxd import __version__
from maxd.agent.tools.mcp_server import MCP_PATH, MEMORY_MCP_PATH, LocalMcp
from maxd.api.activity import register_activity
from maxd.api.approvals import register_approvals
from maxd.api.auth import require_device_token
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
from maxd.api.reports import register_reports
from maxd.api.responses import (
    ActiveRunOut,
    ActiveRunState,
    ChatRunState,
    CreatedRun,
    HealthOut,
    StoppedRunsOut,
    VersionOut,
)
from maxd.api.run_events import register_run_events
from maxd.api.run_launch import (
    SCHEDULED_RUN_LIMIT_SECONDS,
    EngineClosing,
    RunLauncher,
    RunToolAccess,
)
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
from maxd.private_data import ensure_private_data_dir, tighten_private_files
from maxd.providers.base import Provider
from maxd.recovery import recover_interrupted_runs
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.activity import ActivityStore
from maxd.store.approvals import ApprovalStore
from maxd.store.chat_queue import MessageIDConflict
from maxd.store.goals import GoalStore, ScheduleStore
from maxd.store.run_queue import latest_finished_for_prompt

logger = logging.getLogger(__name__)

API_VERSION = 2

# One message is at most this many characters; over it the route answers 422.
MAX_MESSAGE_TEXT_LENGTH = 100_000


class MessageText(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_MESSAGE_TEXT_LENGTH)


class CreateMessageBody(MessageText):
    """Body of POST /v1/conversations/{id}/messages."""

    message_id: UUID4 | None = None


def _admit_message(
    launcher: RunLauncher, conversation_id: str, text: str, message_id: UUID4 | None
) -> CreatedRun:
    try:
        run_id = launcher.interactive(conversation_id, text, message_id.hex if message_id else None)
    except EngineClosing:
        raise HTTPException(status_code=503, detail="engine is stopping") from None
    except MessageIDConflict:
        raise HTTPException(status_code=409, detail="message id already used") from None
    if run_id is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    run = RunStore(launcher.settings.database_path).get_run(run_id)
    state = cast(ChatRunState, run.status) if run else None
    return CreatedRun(run_id=run_id, run_state=state)


def _register_message_route(protected: APIRouter, launcher: RunLauncher) -> None:
    @protected.post("/v1/conversations/{conversation_id}/messages", status_code=201)
    async def create_message(conversation_id: str, body: CreateMessageBody) -> CreatedRun:
        return _admit_message(launcher, conversation_id, body.text, body.message_id)

    @protected.put("/v1/conversations/{conversation_id}/messages/{message_id}", status_code=201)
    async def put_message(conversation_id: str, message_id: UUID4, body: MessageText) -> CreatedRun:
        # Distinct route so rollback between discovery and retry cannot submit
        # a duplicate to the older POST handler that ignores message_id.
        return _admit_message(launcher, conversation_id, body.text, message_id)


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
                status=cast(ActiveRunState, run.status),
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
    ensure_private_data_dir(settings.data_dir)
    files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    token_store = DeviceTokenStore(settings.database_path)
    token_store.initialize()
    conversation_store = ConversationStore(settings.database_path)
    conversation_store.initialize()
    run_store = RunStore(settings.database_path)
    run_store.initialize()
    tighten_private_files(settings.data_dir)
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
    launcher = RunLauncher(
        settings,
        provider,
        require_desktop_ready,
        access,
        approval_broker,
        SCHEDULED_RUN_LIMIT_SECONDS,
    )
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
        return VersionOut(api_version=API_VERSION, engine_version=__version__, chat_queue=True)

    register_conversations(protected, conversation_store, run_store)
    _register_message_route(protected, launcher)
    register_run_events(protected, run_store, settings)
    _register_run_stop_routes(protected, launcher, run_store)
    register_live_route(app, sessions, live_hub, desktop)
    register_live_route(tailnet, sessions, live_hub, desktop)
    register_approvals(protected, approval_broker)
    register_goals(protected, goals)
    register_schedules(protected, schedules, schedules_changed, clock, settings.provider)
    register_activity(protected, ActivityStore(settings.database_path))
    register_feed(protected, settings.database_path)
    register_ideas(protected, ideas, schedules, schedules_changed)
    register_memory(protected, files)
    register_permissions(protected)
    register_push_token(protected, token_store)
    register_reports(protected, settings)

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
