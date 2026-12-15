"""Console entry point: run maxd on 127.0.0.1:8770."""

import argparse
import asyncio
import logging
import os
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import cast

import httpx
from fastapi import FastAPI

from maxd.agent.local_time import system_locale
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.browser_actions import ReplayRunner
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.memory import MemoryTools, consolidation_registry
from maxd.agent.tools.registry import ToolRegistry
from maxd.agent.tools.schedule_actions import ScheduledActions
from maxd.api.app import (
    MemoryMaintenance,
    create_app,
    create_app_with_approvals,
    create_app_with_maintenance,
)
from maxd.api.listeners import serve_listeners
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.replay_trail import ReplayTrail
from maxd.browser.schedule_replay import ScheduleRecordings
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.data_dir_lock import DataDirLock
from maxd.desktop.mac import MacDriver
from maxd.desktop.pointer import PointerOverlay
from maxd.desktop.service import DesktopService
from maxd.diagnostics.current import set_sink, utc_now
from maxd.diagnostics.download_files import remove_abandoned_bundles
from maxd.diagnostics.sink import DiagnosticsSink
from maxd.files.bundle import running_bundle
from maxd.files.refused import ProtectedPaths
from maxd.health_report import print_health_report
from maxd.json_logging import configure_logging
from maxd.live.help import HelpBroker
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.consolidation import BACKUP_DIR_NAME, COOLDOWN, MemoryConsolidation
from maxd.notify.service import build_notifier
from maxd.private_data import ensure_private_data_dir, tighten_private_files
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.scripted import ScriptedProvider, load_script
from maxd.providers.secrets import Secrets
from maxd.run_watchers import RunWatchers
from maxd.secret_requests.broker import SecretBroker
from maxd.secret_requests.vault_seam import UnavailableSecretVault
from maxd.settings import Settings
from maxd.skill_import_preview import PREVIEW_SKILL_IMPORT_FLAG, print_skill_preview
from maxd.store import DeviceTokenStore, NewerDatabaseError
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.local_token import computer_name, ensure_local_token
from maxd.store.migrations import known_count
from maxd.store.policy import PolicyStore
from maxd.store.runs import RunStore
from maxd.store.secret_requests import SecretRequestStore
from maxd.tool_wiring import shell_tools_on_this_mac as _shell_tools
from maxd.tool_wiring import tool_registry as tool_registry
from maxd.vault.debug_guard import debug_enables_password_logging

logger = logging.getLogger(__name__)


class ClaudeNotFoundError(RuntimeError):
    """The Claude Code CLI that the default provider runs is not installed."""


def _claude_executable() -> Path:
    """``MAX_CLAUDE_PATH`` when set (launchd gives maxd a minimal PATH), else ``claude`` on
    PATH."""
    configured = os.environ.get("MAX_CLAUDE_PATH")
    found = configured or shutil.which("claude")
    if found is None or not Path(found).is_file():
        raise ClaudeNotFoundError(
            "Claude Code is not installed or not on PATH; install it, sign in with "
            "`claude`, or set MAX_CLAUDE_PATH to the executable"
            + (f" (MAX_CLAUDE_PATH={configured})" if configured else "")
        )
    return Path(found)


def protected_paths(claude: Path) -> ProtectedPaths:
    """What the file tools refuse besides the home list: the CLI that runs every
    turn, its config dir when ``CLAUDE_CONFIG_DIR`` moves it, this interpreter and
    its base Python, maxd's own code and the Max.app that started it."""
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return ProtectedPaths(
        provider_cli=claude,
        provider_config=Path(config_dir) if config_dir else None,
        interpreter=(
            Path(sys.prefix),
            Path(sys.base_prefix),
            Path(os.path.realpath(sys.executable)).parent,
        ),
        engine=Path(__file__).resolve().parent,
        app_bundle=running_bundle(),
    )


@dataclass(frozen=True, slots=True)
class ClaudeConfig:
    cwd: Path


@dataclass(frozen=True, slots=True)
class OpenCodeGoConfig:
    model: str


@dataclass(frozen=True, slots=True)
class ScriptedConfig:
    script_file: Path


def provider_config(settings: Settings) -> ClaudeConfig | OpenCodeGoConfig | ScriptedConfig:
    """Select provider configuration without starting a process or network client."""
    if settings.provider == "opencode-go":
        return OpenCodeGoConfig(settings.opencode_go_model)
    if settings.provider == "scripted":
        script_file = settings.scripted_provider_file
        if script_file is None:  # settings validation already refuses this
            raise ValueError("MAX_PROVIDER=scripted also needs MAX_SCRIPTED_PROVIDER_FILE")
        return ScriptedConfig(script_file)
    return ClaudeConfig(settings.data_dir)


async def _serve(settings: Settings, app: FastAPI) -> None:
    await serve_listeners(settings, app, cast(FastAPI, app.state.tailnet_app))


async def _run_scripted(settings: Settings, config: ScriptedConfig) -> None:
    # Test mode only (settings refuse it otherwise): replay the script,
    # with approval steps asked through the real gate and broker.
    browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
    broker = ApprovalBroker(
        ApprovalStore(settings.database_path), settings.approval_timeout_seconds
    )
    tokens = RunTokens()
    gate = ApprovalGate(broker, tokens, PolicyStore(settings.database_path))
    provider = ScriptedProvider(load_script(config.script_file), gate, tokens)
    mcp = LocalMcp(browser, ToolRegistry(()), tokens, steering_database=settings.database_path)
    await _serve(settings, create_app_with_approvals(settings, provider, mcp, broker))


async def _run_opencode_go(settings: Settings, config: OpenCodeGoConfig) -> None:
    async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
        provider = OpenCodeGo(client, Secrets.system(), config.model, ())
        await _serve(settings, create_app(settings, provider))


async def _run_claude(settings: Settings, config: ClaudeConfig) -> None:
    claude = _claude_executable()
    browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
    # Max's own pointer while it acts (task 607): maxd starts the
    # helper as its child, so MaxAgent launches nothing new. Off a Mac
    # there is no desktop to draw on and steps simply show nothing.
    pointer = PointerOverlay(enabled=sys.platform == "darwin", locale=system_locale)
    desktop = DesktopService(MacDriver(settings.data_dir), monotonic, pointer)
    broker = ApprovalBroker(ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS)
    # The vault seam is unavailable until tasks 309/310 wire the signed
    # helper; the card, the wait and the signed save ship now (task 576).
    secret_broker = SecretBroker(
        SecretRequestStore(settings.database_path),
        APPROVAL_TIMEOUT_SECONDS,
        UnavailableSecretVault(),
    )
    help_broker = HelpBroker(browser.owner_control, RunStore(settings.database_path).append_event)
    tokens = RunTokens()
    policy = PolicyStore(settings.database_path)
    gate = ApprovalGate(broker, tokens, policy)
    shell_tools = _shell_tools(settings, gate)
    try:
        memory_files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
        memory_tools = MemoryTools(
            memory_files, gate, settings.data_dir / BACKUP_DIR_NAME, settings.database_path
        )
        consolidation = MemoryConsolidation(
            settings.data_dir, memory_files, policy, COOLDOWN, memory_tools.writer
        )
        memory_tools.on_memory_change(consolidation.changed)
        trail = ReplayTrail()
        registry = tool_registry(
            settings,
            browser,
            desktop,
            gate,
            memory_tools,
            replay_trail=trail,
            secret_broker=secret_broker,
            shell_tools=shell_tools,
            protected=protected_paths(claude),
            help_broker=help_broker,
        )
        scheduled_actions = ScheduledActions(
            ReplayRunner(browser, registry),
            trail,
            ScheduleRecordings(settings.data_dir / "browser-actions" / "schedules"),
            settings.database_path,
        )
        mcp = LocalMcp(
            browser,
            registry,
            tokens,
            scheduled_actions=scheduled_actions,
            steering_database=settings.database_path,
        )
        claude_provider = ClaudeSubscriptionProvider(
            executable=claude,
            cwd=config.cwd,
        )
        # Tidy runs get a separate endpoint and token set: their tokens open nothing on /mcp,
        # and with no steering database the tidy endpoint can never steer (task 340).
        # Their gate shares the broker and policy but checks liveness
        # against the tidy token set, never the chat one.
        tidy_tokens = RunTokens()
        tidy_gate = ApprovalGate(broker, tidy_tokens, policy)
        tidy = LocalMcp(browser, consolidation_registry(consolidation, tidy_gate), tidy_tokens)
        app = create_app_with_maintenance(
            settings,
            claude_provider,
            mcp,
            broker,
            MemoryMaintenance(consolidation, tidy),
            secret_broker,
            shell_tools,
        )
        # Pushes are off unless the key id, the team id, the topic and the key
        # are all present; this logs which one is missing and never fails.
        # The watcher registry is the app's own: the SSE route records the
        # devices reading a run there, and the notifier skips their pushes.
        notifier = await build_notifier(
            settings,
            Secrets.system(),
            DeviceTokenStore(settings.database_path),
            ScheduleStore(settings.database_path),
            broker,
            cast(RunWatchers, app.state.run_watchers),
            secret_broker,
            help_broker,
        )
        if notifier is not None:
            memory_tools.on_soul_change(notifier.soul_changed)
        try:
            await _serve(settings, app)
        finally:
            if notifier is not None:
                await notifier.close()
    finally:
        try:  # No background shell job outlives maxd (review-424-r2).
            await shell_tools.close()
        finally:
            await desktop.close()


async def _run(
    settings: Settings, config: ClaudeConfig | OpenCodeGoConfig | ScriptedConfig
) -> None:
    if isinstance(config, ScriptedConfig):
        await _run_scripted(settings, config)
        return
    if isinstance(config, OpenCodeGoConfig):
        await _run_opencode_go(settings, config)
        return
    await _run_claude(settings, config)


def report_settings(settings: Settings) -> None:
    """Say where each setting comes from, and why a file was ignored, never a value.

    A broken settings file never stops maxd: its values are ignored, so the
    engine starts with the ones it can trust.
    """
    for problem in settings.file_problems:
        logger.error(
            "settings_file_problem",
            extra={
                "path": str(problem.path),
                "setting": problem.setting,
                "reason": problem.reason,
            },
        )
    logger.info(
        "settings_sources",
        extra={"file": str(settings.settings_path), "sources": dict(settings.sources)},
    )


SCHEMA_VERSION_FLAG = "--schema-version"


def main(argv: Sequence[str] | None = None) -> None:
    """Run the engine daemon, or print the store schema version this build knows.

    ``maxd --schema-version`` prints the ``PRAGMA user_version`` this build migrates a
    store to and exits without reading settings or touching the data directory. The
    Mac installer runs it on a staged engine so it never installs one older than the
    database.

    ``maxd --health-report`` prints aggregate run counts from the existing store.
    """
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments == [SCHEMA_VERSION_FLAG]:
        print(known_count())
        return
    if arguments[:1] == ["--health-report"]:
        argparse.ArgumentParser(prog="maxd --health-report").parse_args(arguments[1:])
        status = print_health_report(Settings.from_env(os.environ).database_path)
        if status:
            raise SystemExit(status)
        return
    if arguments[:1] == ["--health-report"]:
        argparse.ArgumentParser(prog="maxd --health-report").parse_args(arguments[1:])
        status = print_health_report(Settings.from_env(os.environ).database_path)
        if status:
            raise SystemExit(status)
        return
    if arguments[:1] == [PREVIEW_SKILL_IMPORT_FLAG]:
        if (code := print_skill_preview(arguments[1:])) != 0:
            raise SystemExit(code)
        return
    settings = Settings.load(os.environ)
    configure_logging(logging.INFO, settings.log_dir)
    if debug_enables_password_logging():
        # Fail closed before anything starts: Playwright's password
        # logging must never run next to the vault.
        logger.error("debug_pw_refused")
        raise SystemExit(1)
    set_sink(DiagnosticsSink(settings.log_dir, utc_now))
    report_settings(settings)
    ensure_private_data_dir(settings.data_dir)
    # One maxd per data directory, taken before the store is opened: a second
    # process must not migrate the store, interrupt the live runs or sweep
    # the prompt files of the engine that already serves this directory.
    # MaxAgent serializes its own launches; `uv run maxd` does not.
    data_dir_lock = DataDirLock(settings.data_dir)
    if not data_dir_lock.acquire():
        logger.error("data_dir_in_use", extra={"data_dir": str(settings.data_dir)})
        raise SystemExit(1)
    # With the data-directory lock held, no earlier engine owns these files.
    try:
        remove_abandoned_bundles(settings.data_dir)
    except OSError as error:
        logger.warning("diagnostic_download_sweep_failed", extra={"errno": error.errno})
    _start(settings)


def _start(settings: Settings) -> None:
    """Open the store, announce the start and serve until the process ends."""
    token_store = DeviceTokenStore(settings.database_path)
    try:
        token_store.initialize()
    except NewerDatabaseError as error:
        # Fail closed before anything else starts: an older maxd must not
        # write to a schema it does not know.
        logger.error(
            "database_newer_than_maxd",
            extra={
                "stored_version": error.stored_version,
                "known_version": error.known_version,
                "unknown_migrations": list(error.unknown_ids),
                "database_path": str(settings.database_path),
            },
        )
        raise SystemExit(1) from error
    token_file = ensure_local_token(token_store, settings.data_dir)
    token_store.set_local_name(computer_name())
    tighten_private_files(settings.data_dir)
    logger.info(
        "maxd_starting",
        extra={
            "host": settings.host,
            "port": settings.port,
            "provider": settings.provider,
            "apns_configured": settings.apns_configured,
            "local_token_file": str(token_file),
        },
    )
    asyncio.run(_run(settings, provider_config(settings)))
