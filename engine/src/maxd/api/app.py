"""FastAPI application factory."""

import asyncio
import logging
from dataclasses import dataclass

from fastapi import FastAPI

from maxd import __version__
from maxd.agent.local_time import system_locale, system_zone
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.shell import ShellTools
from maxd.api.app_wiring import MemoryMaintenance, start_memory_maintenance
from maxd.api.app_wiring import build_launcher as _build_launcher
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.lifespan import engine_lifespan
from maxd.api.listeners import McpTransportRoute
from maxd.api.mail_loop import background_loops
from maxd.api.message_bodies import MAX_MESSAGE_TEXT_LENGTH as MAX_MESSAGE_TEXT_LENGTH
from maxd.api.parts import EngineParts
from maxd.api.routes import register_routes
from maxd.api.run_launch import RunLauncher
from maxd.api.settings import RestartSignal
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.replay_store import RecipeStore
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.browser.teach_service import LESSON_SECONDS, TeachService
from maxd.ideas.store import IdeaStore
from maxd.live import BrowserLiveHub
from maxd.live.desktop import desktop_hub
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.backups import BACKUP_DIR_NAME
from maxd.memory.reflection_wiring import MemoryReflection
from maxd.memory.writer import MemoryWriter
from maxd.notify.presence import ClientPresence
from maxd.pairing.sessions import DeviceSessions
from maxd.pairing.state import Pairing
from maxd.private_data import (
    ensure_private_data_dir,
    remove_stale_system_prompt_files,
    tighten_private_files,
)
from maxd.providers.base import Provider
from maxd.recovery import recover_interrupted_runs
from maxd.run_watchers import RunWatchers
from maxd.schedules.hook_secrets import HookSecretStore, KeychainHookSecrets
from maxd.schedules.scheduler import SystemClock
from maxd.secret_requests.broker import SecretBroker
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore, initialize_database
from maxd.store.attachments import AttachmentStore
from maxd.store.goals import GoalStore, ScheduleStore
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.skills import SkillStore
from maxd.vault.helper import VaultHelper
from maxd.vault.protocol import VAULT_HELPER_TIMEOUT_SECONDS
from maxd.vault.store import VaultStore

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings, provider: Provider | None, *, skills_test_harness: bool = False
) -> FastAPI:
    """Create the engine API app.

    Add every route except ``GET /v1/health`` to the protected router so the
    device-token dependency always applies. ``provider`` is the model
    provider for runs, or ``None`` when none is configured yet.
    """
    browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
    return _create_app(
        settings, provider, browser, None, None, None, skills_test_harness=skills_test_harness
    )


def create_app_with_browser(
    settings: Settings, provider: Provider | None, browser: BrowserService
) -> FastAPI:
    """Create the engine API on a given browser service (tests and benches pick its config)."""
    return _create_app(settings, provider, browser, None, None, None)


def create_app_with_hook_secrets(
    settings: Settings, provider: Provider | None, hook_secrets: HookSecretStore
) -> FastAPI:
    """Create the engine API on a given hook secret store (tests inject a fake)."""
    browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
    return _create_app(settings, provider, browser, None, None, None, hook_secrets=hook_secrets)


def create_app_with_mcp(settings: Settings, provider: Provider, mcp: LocalMcp) -> FastAPI:
    """Create the engine API and its process-local tools endpoint."""
    return _create_app(settings, provider, mcp.browser, mcp, None, None)


def create_app_with_approvals(
    settings: Settings,
    provider: Provider,
    mcp: LocalMcp,
    broker: ApprovalBroker,
    secret_broker: SecretBroker | None = None,
) -> FastAPI:
    """Create the local tool app, sharing one broker between its gate and device routes.

    ``secret_broker`` shares the secret-card broker between the tool
    and the device routes the same way.
    """
    return _create_app(
        settings, provider, mcp.browser, mcp, broker, None, secret_broker=secret_broker
    )


def create_app_with_maintenance(
    settings: Settings,
    provider: Provider,
    mcp: LocalMcp,
    broker: ApprovalBroker,
    memory: MemoryMaintenance,
    secret_broker: SecretBroker | None = None,
    shell_tools: ShellTools | None = None,
    presence: ClientPresence | None = None,
) -> FastAPI:
    """Create the local tool app with memory maintenance wired.

    ``shell_tools`` is the daemon's shared shell tools, so deleting a
    chat kills its background jobs (review-424-r3). ``presence`` is the
    daemon's shared client presence, so the live socket reports into
    the same object the push notifier reads (task 884).
    """
    return _create_app(
        settings,
        provider,
        mcp.browser,
        mcp,
        broker,
        memory,
        secret_broker,
        shell_tools,
        presence=presence,
    )


def _prepare_stores(
    settings: Settings,
) -> tuple[MemoryFiles, DeviceTokenStore, ConversationStore, RunStore]:
    # Startup: seed IDENTITY.md, SOUL.md and MEMORY.md from defaults/ when missing. A
    # missing template fails here, before the app serves anything.
    ensure_private_data_dir(settings.data_dir)
    files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    # Migrations run once, here at startup; store methods no longer
    # re-check the schema on every call.
    initialize_database(settings.database_path)
    token_store = DeviceTokenStore(settings.database_path)
    conversation_store = ConversationStore(settings.database_path)
    run_store = RunStore(settings.database_path)
    tighten_private_files(settings.data_dir)
    # A crash leaves runs in flight; end them before this process serves a
    # request or the scheduler starts, so no client waits on an event that
    # will never arrive.
    recover_interrupted_runs(run_store, logger)
    # A crash also leaves the run's system-prompt file behind; it holds
    # IDENTITY.md, SOUL.md and MEMORY.md, so sweep it before serving anything.
    stale_prompts = remove_stale_system_prompt_files(settings.data_dir)
    if stale_prompts:
        logger.info("stale_system_prompt_removed", extra={"count": stale_prompts})
    return files, token_store, conversation_store, run_store


@dataclass(frozen=True, slots=True)
class _StoreParts:
    files: MemoryFiles
    memory_writer: MemoryWriter
    token_store: DeviceTokenStore
    conversation_store: ConversationStore
    run_store: RunStore
    clock: SystemClock
    pairing: Pairing
    sessions: DeviceSessions


def _build_stores_and_sessions(settings: Settings) -> _StoreParts:
    files, token_store, conversation_store, run_store = _prepare_stores(settings)
    memory_writer = MemoryWriter.production(
        files,
        MemoryHistoryStore(settings.database_path),
        settings.data_dir / BACKUP_DIR_NAME,
    )
    # Settle any memory write a crash left pending, against the files.
    memory_writer.reconcile()
    clock = SystemClock()
    pairing = Pairing(
        token_store,
        clock.now,
        code_seconds=settings.pairing_code_seconds,
        confirm_seconds=settings.pairing_confirm_seconds,
    )
    sessions = DeviceSessions(token_store, clock.now)
    return _StoreParts(
        files,
        memory_writer,
        token_store,
        conversation_store,
        run_store,
        clock,
        pairing,
        sessions,
    )


def _build_ideas_and_reflection(
    settings: Settings,
    provider: Provider | None,
    memory: MemoryMaintenance | None,
    stores: _StoreParts,
    launcher: RunLauncher,
) -> tuple[GoalStore, IdeaGeneration, MemoryReflection | None]:
    goals = GoalStore(settings.database_path)
    ideas = IdeaGeneration(
        IdeaStore(settings.data_dir / "ideas.json"),
        stores.files,
        goals,
        launcher,
        stores.clock,
        system_zone,
        system_locale,
    )
    reflection = (
        start_memory_maintenance(
            settings, launcher, memory, stores.files, stores.memory_writer, provider
        )
        if memory is not None
        else None
    )
    return goals, ideas, reflection


def _build_teach_service(settings: Settings, browser: BrowserService) -> TeachService:
    return TeachService(
        browser.open_teach_tab,
        RecipeStore(settings.data_dir / "browser-actions"),
        engine_ports=browser.engine_ports,
        seconds=LESSON_SECONDS,
    )


def _build_parts(
    settings: Settings,
    provider: Provider | None,
    browser: BrowserService,
    mcp: LocalMcp | None,
    broker: ApprovalBroker | None,
    memory: MemoryMaintenance | None,
    secret_broker: SecretBroker | None = None,
    shell_tools: ShellTools | None = None,
    hook_secrets: HookSecretStore | None = None,
    presence: ClientPresence | None = None,
) -> EngineParts:
    live_hub = BrowserLiveHub(browser.session)
    desktop = desktop_hub()
    stores = _build_stores_and_sessions(settings)
    schedules = ScheduleStore(settings.database_path)
    approval_broker, secrets, launcher = _build_launcher(
        settings, provider, mcp, broker, browser, stores.clock, secret_broker
    )
    goals, ideas, reflection = _build_ideas_and_reflection(
        settings, provider, memory, stores, launcher
    )
    return EngineParts(
        live_hub,
        desktop,
        stores.files,
        stores.memory_writer,
        stores.token_store,
        stores.conversation_store,
        stores.run_store,
        schedules,
        hook_secrets or KeychainHookSecrets.system(),
        asyncio.Event(),
        stores.clock,
        stores.pairing,
        stores.sessions,
        approval_broker,
        secrets,
        launcher,
        goals,
        ideas,
        (mcp,) if mcp is not None else (),
        AttachmentStore(settings.database_path, settings.attachments_dir),
        browser,
        browser.owner_control,
        RunWatchers(),
        _build_teach_service(settings, browser),
        mcp is not None and settings.provider == "claude-subscription",
        browser.escape_stop,
        shell_tools.kill_chat_jobs if shell_tools is not None else None,
        browser.reset,
        shell_tools.kill_all_jobs if shell_tools is not None else None,
        reflection.run_forever if reflection is not None else None,
        presence=presence if presence is not None else ClientPresence(),
    )


def _build_surfaces(
    settings: Settings,
    provider: Provider | None,
    browser: BrowserService,
    parts: EngineParts,
    mcp: LocalMcp | None,
) -> tuple[FastAPI, FastAPI, RestartSignal]:
    app = FastAPI(
        title="Max engine",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=engine_lifespan(
            browser,
            parts.live_hub,
            parts.mcps,
            parts.schedules,
            parts.launcher,
            parts.clock,
            parts.schedules_changed,
            parts.ideas,
            parts.pairing,
            parts.desktop,
            parts.teach,
            parts.attachments,
            parts.approval_broker,
            VaultStore(
                settings.database_path,
                VaultHelper(timeout=VAULT_HELPER_TIMEOUT_SECONDS),
            ),
            background_loops(settings, mcp, parts.launcher)
            + ((("memory-reflection", parts.reflection_loop),) if parts.reflection_loop else ()),
            esc_enabled=mcp is not None and not settings.test_mode,
        ),
    )
    tailnet = FastAPI(title="Max tailnet API", docs_url=None, redoc_url=None, openapi_url=None)
    tailnet.state.device_sessions = parts.sessions
    app.state.device_sessions = parts.sessions
    app.state.tailnet_app = tailnet
    app.state.browser = browser
    if mcp is not None:
        app.router.routes.append(McpTransportRoute(MCP_PATH, endpoint=mcp))
    app.state.settings = settings
    restart = RestartSignal(parts.launcher.begin_closing)
    app.state.restart_signal = restart
    app.state.token_store = parts.token_store
    app.state.provider = provider
    app.state.live_browser = parts.live_hub
    app.state.desktop_live = parts.desktop
    app.state.run_tasks = parts.launcher.tasks
    app.state.run_watchers = parts.run_watchers
    app.state.approval_broker = parts.approval_broker
    return app, tailnet, restart


def _create_app(
    settings: Settings,
    provider: Provider | None,
    browser: BrowserService,
    mcp: LocalMcp | None,
    broker: ApprovalBroker | None,
    memory: MemoryMaintenance | None,
    secret_broker: SecretBroker | None = None,
    shell_tools: ShellTools | None = None,
    hook_secrets: HookSecretStore | None = None,
    presence: ClientPresence | None = None,
    *,
    skills_test_harness: bool = False,
) -> FastAPI:
    if skills_test_harness and (
        not settings.test_mode or settings.provider != "claude-subscription"
    ):
        raise ValueError("Skills require an explicit supported test harness.")
    parts = _build_parts(
        settings,
        provider,
        browser,
        mcp,
        broker,
        memory,
        secret_broker,
        shell_tools,
        hook_secrets,
        presence,
    )
    if skills_test_harness:
        SkillStore(settings.database_path).expire()
        parts.launcher.skills_enabled = True
    app, tailnet, restart = _build_surfaces(settings, provider, browser, parts, mcp)
    register_routes(settings, app, tailnet, parts, restart)
    logger.info("app_created", extra={"data_dir": str(settings.data_dir)})
    return app
