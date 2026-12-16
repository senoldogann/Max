"""FastAPI application factory."""

import asyncio
import logging
from dataclasses import dataclass

from fastapi import FastAPI

from maxd import __version__
from maxd.agent.local_time import system_locale, system_zone
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.shell import ShellTools
from maxd.api.go_run import public_go_tools
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.lifespan import engine_lifespan
from maxd.api.listeners import McpTransportRoute
from maxd.api.mail_loop import background_loops
from maxd.api.message_bodies import MAX_MESSAGE_TEXT_LENGTH as MAX_MESSAGE_TEXT_LENGTH
from maxd.api.parts import EngineParts
from maxd.api.routes import register_routes
from maxd.api.run_launch import RUN_LIMITS, RunLauncher, RunToolAccess
from maxd.api.settings import RestartSignal
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.replay_store import RecipeStore
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.browser.teach_service import LESSON_SECONDS, TeachService
from maxd.desktop.keep_awake import system_keep_awake
from maxd.desktop.screen import require_desktop_ready
from maxd.ideas.store import IdeaStore
from maxd.live import BrowserLiveHub
from maxd.live.desktop import desktop_hub
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.consolidation import BACKUP_DIR_NAME, MemoryConsolidation
from maxd.memory.reflection_wiring import MemoryReflection
from maxd.memory.review_trigger import MemoryReview, memory_policy, wire_memory_review
from maxd.memory.writer import MemoryWriter
from maxd.pairing.sessions import DeviceSessions
from maxd.pairing.state import Pairing
from maxd.private_data import (
    ensure_private_data_dir,
    remove_stale_system_prompt_files,
    tighten_private_files,
)
from maxd.providers.base import Provider
from maxd.providers.opencode_go import OpenCodeGo
from maxd.recovery import recover_interrupted_runs
from maxd.run_watchers import RunWatchers
from maxd.schedules.hook_secrets import HookSecretStore, KeychainHookSecrets
from maxd.schedules.scheduler import SystemClock
from maxd.secret_requests.broker import SecretBroker
from maxd.secret_requests.vault_seam import UnavailableSecretVault
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore, initialize_database
from maxd.store.approvals import ApprovalStore
from maxd.store.attachments import AttachmentStore
from maxd.store.goals import GoalStore, ScheduleStore
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.memory_proposed import MemoryProposedStore
from maxd.store.memory_reflection import MemoryReflectionStore
from maxd.store.memory_review_state import MemoryReviewStateStore
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import latest_tidy_finish
from maxd.store.secret_requests import SecretRequestStore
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


@dataclass(frozen=True, slots=True)
class MemoryMaintenance:
    """Memory maintenance wiring (task 546 final wiring).

    ``writer`` is the chat tools' memory writer: when given, the keyed
    memory review replaces the tidy — committed writes on that writer
    and on the app's owner-save writer trigger review passes, and the
    tidy is never started. ``state``/``tokens`` are the old tidy and
    its run tokens, kept only until the removal slices delete them
    (and the legacy start path below, which tests still exercise
    directly; the tidy MCP endpoint itself is gone).
    """

    state: MemoryConsolidation
    writer: MemoryWriter | None = None
    tokens: RunTokens | None = None


def create_app_with_maintenance(
    settings: Settings,
    provider: Provider,
    mcp: LocalMcp,
    broker: ApprovalBroker,
    memory: MemoryMaintenance,
    secret_broker: SecretBroker | None = None,
    shell_tools: ShellTools | None = None,
) -> FastAPI:
    """Create the local tool app with memory maintenance wired.

    ``shell_tools`` is the daemon's shared shell tools, so deleting a
    chat kills its background jobs (review-424-r3).
    """
    if memory.tokens is not None and memory.tokens is mcp.tokens:
        raise ValueError("The memory tidy run needs its own run tokens.")
    return _create_app(
        settings, provider, mcp.browser, mcp, broker, memory, secret_broker, shell_tools
    )


def _start_memory_maintenance(
    settings: Settings,
    launcher: RunLauncher,
    memory: MemoryMaintenance,
    files: MemoryFiles,
    writer: MemoryWriter,
    provider: Provider | None,
) -> MemoryReflection | None:
    """Start memory maintenance: keyed review when wired, else the tidy.

    With ``memory.writer`` set (the daemon), review passes replace the
    tidy: both writers' committed writes (chat, reflection, owner
    saves) evaluate, dispatch goes through the launcher's
    ``memory_review`` entry so Stop, stop-all, the watchdog and
    shutdown reach the pass, and an over-budget or loose-line file at
    startup rechecks without waiting for a write. Without it, the
    legacy tidy start remains for the tidy tests until removal.
    """
    if memory.writer is not None and provider is not None:
        review = MemoryReview(
            data_dir=settings.data_dir,
            files=files,
            writer=writer,
            provider=provider,
            state=MemoryReviewStateStore(settings.database_path),
            policy=memory_policy(PolicyStore(settings.database_path)),
            dispatch=lambda work: launcher.memory_review(lambda run: work()),
            refuse=launcher.refuse_when_closing,
            choice=lambda: settings.claude_choice,
            tidy_last_finished=lambda: latest_tidy_finish(settings.database_path),
        )
        try:
            loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        wire_memory_review(writer, review, loop)
        wire_memory_review(memory.writer, review, loop)
        if loop is not None:
            review.changed()
        db = settings.database_path
        return MemoryReflection(
            files, writer, provider, MemoryReflectionStore(db), MemoryProposedStore(db),
            MemoryHistoryStore(db), policy=memory_policy(PolicyStore(db)),
            dispatch=lambda work: launcher.memory_reflection(lambda run: work()),
            refuse=launcher.refuse_when_closing, mode=settings.memory_reflection_mode,
            choice=lambda: settings.claude_choice)  # fmt: skip
    # The tidy endpoint is removed (task 546); this legacy start path
    # is test-only until the next removal slice, and its fake
    # providers call the restricted registry in-process, so the URL
    # is never served.
    tidy = RunToolAccess(
        f"http://127.0.0.1:{settings.port}/mcp/memory-tidy",
        memory.tokens if memory.tokens is not None else RunTokens(),
    )
    memory.state.start_with(
        lambda snapshot: launcher.consolidate(tidy, snapshot),
        latest_tidy_finish(settings.database_path),
        launcher.refuse_when_closing,
    )
    # Reconstruction rechecks too (task 779): memory already over
    # budget at startup schedules the tidy without waiting for a write.
    # The daemon builds the app on its loop; a synchronous construction
    # (tests) has no loop to launch or recheck on, and changed() would
    # stamp a failed finish, so it waits for the first write instead.
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return None
    try:
        memory.state.changed(len(files.snapshot("memory").data))
    except OSError:
        logger.exception("memory_consolidation_size_check_failed")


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


def _build_launcher(
    settings: Settings,
    provider: Provider | None,
    mcp: LocalMcp | None,
    broker: ApprovalBroker | None,
    browser: BrowserService,
    clock: SystemClock,
    secret_broker: SecretBroker | None = None,
) -> tuple[ApprovalBroker, SecretBroker, RunLauncher]:
    access = (
        RunToolAccess(
            f"http://127.0.0.1:{settings.port}{MCP_PATH}",
            mcp.tokens,
            scheduled_actions=mcp.scheduled_actions,
            sub_agents=True,
        )
        if mcp
        else None
    )
    approval_broker = broker or ApprovalBroker(
        ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS
    )
    go_tools = (
        public_go_tools(approval_broker, PolicyStore(settings.database_path), browser.owner_control)
        if mcp is None and settings.provider == "opencode-go" and isinstance(provider, OpenCodeGo)
        else None
    )
    # The vault seam stays unavailable until tasks 309/310 wire the
    # signed helper; the card, the wait and the signed save are live.
    secrets = secret_broker or SecretBroker(
        SecretRequestStore(settings.database_path),
        APPROVAL_TIMEOUT_SECONDS,
        UnavailableSecretVault(),
    )
    launcher = RunLauncher(
        settings,
        provider,
        require_desktop_ready,
        access,
        approval_broker,
        RUN_LIMITS,
        clock.now,
        browser,
        system_keep_awake(),
        secrets,
        go_tools=go_tools,
        erase_gate=browser.erase_gate,
        owner_control=browser.owner_control,
    )
    return approval_broker, secrets, launcher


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
) -> EngineParts:
    live_hub = BrowserLiveHub(browser.session)
    desktop = desktop_hub()
    files, token_store, conversation_store, run_store = _prepare_stores(settings)
    memory_writer = MemoryWriter.production(
        files,
        MemoryHistoryStore(settings.database_path),
        settings.data_dir / BACKUP_DIR_NAME,
    )
    # Settle any memory write a crash left pending, against the files.
    memory_writer.reconcile()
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
    approval_broker, secrets, launcher = _build_launcher(
        settings, provider, mcp, broker, browser, clock, secret_broker
    )
    goals = GoalStore(settings.database_path)
    ideas = IdeaGeneration(
        IdeaStore(settings.data_dir / "ideas.json"),
        files,
        goals,
        launcher,
        clock,
        system_zone,
        system_locale,
    )
    reflection = (
        _start_memory_maintenance(settings, launcher, memory, files, memory_writer, provider)
        if memory is not None
        else None
    )
    mcps = (mcp,) if mcp is not None else ()
    return EngineParts(
        live_hub,
        desktop,
        files,
        memory_writer,
        token_store,
        conversation_store,
        run_store,
        schedules,
        hook_secrets or KeychainHookSecrets.system(),
        schedules_changed,
        clock,
        pairing,
        sessions,
        approval_broker,
        secrets,
        launcher,
        goals,
        ideas,
        mcps,
        AttachmentStore(settings.database_path, settings.attachments_dir),
        browser,
        browser.owner_control,
        RunWatchers(),
        TeachService(
            browser.open_teach_tab,
            RecipeStore(settings.data_dir / "browser-actions"),
            engine_ports=browser.engine_ports,
            seconds=LESSON_SECONDS,
        ),
        mcp is not None and settings.provider == "claude-subscription",
        browser.escape_stop,
        shell_tools.kill_chat_jobs if shell_tools is not None else None,
        browser.reset,
        shell_tools.kill_all_jobs if shell_tools is not None else None,
        memory.state.changed if memory is not None and memory.writer is None else None,
        reflection.run_forever if reflection is not None else None,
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
    *,
    skills_test_harness: bool = False,
) -> FastAPI:
    if skills_test_harness and (
        not settings.test_mode or settings.provider != "claude-subscription"
    ):
        raise ValueError("Skills require an explicit supported test harness.")
    parts = _build_parts(
        settings, provider, browser, mcp, broker, memory, secret_broker, shell_tools, hook_secrets
    )
    if skills_test_harness:
        SkillStore(settings.database_path).expire()
        parts.launcher.skills_enabled = True
    app, tailnet, restart = _build_surfaces(settings, provider, browser, parts, mcp)
    register_routes(settings, app, tailnet, parts, restart)
    logger.info("app_created", extra={"data_dir": str(settings.data_dir)})
    return app
