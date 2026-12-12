"""Console entry point: run maxd on 127.0.0.1:8770."""

import asyncio
import logging
import os
import re
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
from fastapi import FastAPI

from maxd.agent.local_time import system_zone
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.calendar import CalendarTools
from maxd.agent.tools.gate import Gate
from maxd.agent.tools.goals import GoalTools
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.memory import MemoryTools, consolidation_registry
from maxd.agent.tools.owner_control import OwnerControlGate, controlled_tools, guard_tools
from maxd.agent.tools.present import PresentItems
from maxd.agent.tools.recall import RecallTools
from maxd.agent.tools.registry import ToolRegistry
from maxd.agent.tools.vault import VaultTools
from maxd.api.app import (
    MemoryMaintenance,
    create_app,
    create_app_with_approvals,
    create_app_with_maintenance,
)
from maxd.api.listeners import serve_listeners
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopService
from maxd.json_logging import configure_logging
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.consolidation import BACKUP_DIR_NAME, COOLDOWN, MemoryConsolidation
from maxd.notify.service import build_notifier
from maxd.private_data import ensure_private_data_dir, tighten_private_files
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.scripted import ScriptedProvider, load_script
from maxd.providers.secrets import Secrets
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, NewerDatabaseError
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import GoalStore, ScheduleStore
from maxd.store.local_token import computer_name, ensure_local_token
from maxd.store.migrations import MIGRATIONS
from maxd.store.policy import PolicyStore
from maxd.store.runs import RunStore
from maxd.vault.helper import VaultHelper
from maxd.vault.protocol import VAULT_HELPER_TIMEOUT_SECONDS
from maxd.vault.store import VaultStore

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


#: The DEBUG namespace that turns on Playwright's password logging.
_DEBUG_PASSWORD_NAMESPACE = "pw:"

#: A made-up Playwright namespace: no real logger uses it, so a
#: DEBUG pattern that enables it can only be a broad one (``pw:*``,
#: ``*``) that would also enable a future real ``pw:`` namespace
#: the fixed list below does not know yet. Disabling every known
#: namespace one by one must not smuggle such a pattern past the
#: guard, so the probe is tested alongside the known ones.
_DEBUG_PROBE_NAMESPACE = "pw:__unknown__"

#: Playwright's debug namespaces (from the installed driver): any of
#: these enabled by DEBUG turns on logging that can carry a filled
#: secret, so maxd refuses to start with them on.
_DEBUG_PASSWORD_NAMESPACES = (
    "pw:",
    "pw:adb",
    "pw:android",
    "pw:api",
    "pw:browser",
    "pw:channel",
    "pw:cli",
    "pw:dispatcher",
    "pw:electron",
    "pw:frame",
    "pw:headless",
    "pw:mcp",
    "pw:page",
    "pw:protocol",
    "pw:server",
    "pw:tools",
)


def _debug_glob(pattern: str) -> "re.Pattern[str]":
    """A ``debug`` package pattern as a regex: ``*`` matches anything, the rest literal."""
    return re.compile("^" + re.escape(pattern).replace(r"\*", ".*?") + "$")


def debug_enables_password_logging() -> bool:
    """Whether DEBUG (or PWDEBUG) asks for Playwright password logging.

    Playwright's debug logging can print request data, and a vault
    secret travels through the browser, so maxd never starts with it
    on. DEBUG is parsed the way the ``debug`` package parses it:
    comma- or space-separated patterns, a leading ``-`` disables; a
    namespace is on when an enable pattern matches it and no disable
    pattern does. So ``*``, ``pw*`` and ``*,-foo`` all refuse, while
    ``*,-pw:*`` allows. A made-up ``pw:`` namespace is tested too,
    so a broad pattern that would enable a future namespace the
    fixed list does not know still refuses. Any non-empty PWDEBUG
    refuses too, and so does the mere presence of DEBUGP, which
    makes Playwright's transport print every protocol message —
    including the fill call that carries the secret.
    """
    if "DEBUGP" in os.environ:
        # Playwright's transport prints every protocol message when
        # DEBUGP is present, even empty: the fill's callFunctionOn
        # argument is the secret, and stdout lands in agent.log.
        return True
    if os.environ.get("PWDEBUG", "").strip():
        return True
    enables: list[str] = []
    disables: list[str] = []
    for token in re.split(r"[\s,]+", os.environ.get("DEBUG", "")):
        if not token:
            continue
        if token.startswith("-"):
            disables.append(token[1:])
        else:
            enables.append(token)
    if not enables:
        return False
    for namespace in (*_DEBUG_PASSWORD_NAMESPACES, _DEBUG_PROBE_NAMESPACE):
        enabled = any(_debug_glob(pattern).match(namespace) for pattern in enables)
        skipped = any(_debug_glob(pattern).match(namespace) for pattern in disables)
        if enabled and not skipped:
            return True
    return False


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
    mcp = LocalMcp(browser, ToolRegistry(()), tokens)
    await _serve(settings, create_app_with_approvals(settings, provider, mcp, broker))


async def _run_opencode_go(settings: Settings, config: OpenCodeGoConfig) -> None:
    async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
        provider = OpenCodeGo(client, Secrets.system(), config.model, ())
        await _serve(settings, create_app(settings, provider))


def tool_registry(
    settings: Settings,
    browser: BrowserService,
    desktop: DesktopService,
    gate: Gate,
    memory_tools: MemoryTools,
) -> ToolRegistry:
    """Every tool a claude-subscription run is served, as the model sees them.

    Public so the eval harness renders the same tools the daemon serves.
    """
    return (
        controlled_tools(browser, desktop, gate, home=Path.home())
        .combined(
            GoalTools(
                GoalStore(settings.database_path),
                gate,
                ScheduleStore(settings.database_path),
                # Only claude-subscription reaches this registry:
                # provider_config (above) sends opencode-go and
                # scripted to their own runners, and _run_claude is
                # the sole tool_registry caller. A schedule created
                # here is pinned to that provider.
                provider="claude-subscription",
                owner_zone=system_zone,
                now=lambda: datetime.now(UTC),
            ).registry()
        )
        .combined(memory_tools.registry())
        .combined(RecallTools(settings.database_path, gate).registry())
        .combined(CalendarTools.on_this_mac(gate).registry())
        .combined(PresentItems().registry())
        .combined(
            # The vault tools, guarded like the other input tools: a fill
            # is refused while the owner holds the run's live view, and
            # goes through the gate (web_browsing, top-level host) before
            # the secret is read. The helper path comes from
            # MAX_VAULT_HELPER_PATH at call time; a missing path makes
            # the vault unavailable, with no fallback.
            guard_tools(
                VaultTools(
                    VaultStore(
                        settings.database_path,
                        VaultHelper(timeout=VAULT_HELPER_TIMEOUT_SECONDS),
                    ),
                    browser,
                    RunStore(settings.database_path),
                    OwnerControlGate(gate, browser.owner_control),
                ).registry(),
                browser.owner_control,
            )
        )
    )


async def _run_claude(settings: Settings, config: ClaudeConfig) -> None:
    claude = _claude_executable()
    browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
    desktop = DesktopService(MacDriver(settings.data_dir))
    broker = ApprovalBroker(ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS)
    tokens = RunTokens()
    policy = PolicyStore(settings.database_path)
    gate = ApprovalGate(broker, tokens, policy)
    try:
        memory_files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
        consolidation = MemoryConsolidation(settings.data_dir, memory_files, policy, COOLDOWN)
        memory_tools = MemoryTools(memory_files, gate, settings.data_dir / BACKUP_DIR_NAME)
        memory_tools.on_memory_change(consolidation.changed)
        registry = tool_registry(settings, browser, desktop, gate, memory_tools)
        mcp = LocalMcp(browser, registry, tokens)
        claude_provider = ClaudeSubscriptionProvider(
            executable=claude,
            cwd=config.cwd,
        )
        # Tidy runs get a separate endpoint and token set: their tokens open nothing on /mcp.
        # Their gate shares the broker and policy but checks liveness
        # against the tidy token set, never the chat one.
        tidy_tokens = RunTokens()
        tidy_gate = ApprovalGate(broker, tidy_tokens, policy)
        tidy = LocalMcp(browser, consolidation_registry(consolidation, tidy_gate), tidy_tokens)
        app = create_app_with_maintenance(
            settings, claude_provider, mcp, broker, MemoryMaintenance(consolidation, tidy)
        )
        # Pushes are off unless the key id, the team id, the topic and the key
        # are all present; this logs which one is missing and never fails.
        notifier = await build_notifier(
            settings,
            Secrets.system(),
            DeviceTokenStore(settings.database_path),
            ScheduleStore(settings.database_path),
            broker,
        )
        if notifier is not None:
            memory_tools.on_soul_change(notifier.soul_changed)
        try:
            await _serve(settings, app)
        finally:
            if notifier is not None:
                await notifier.close()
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
    """
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments == [SCHEMA_VERSION_FLAG]:
        print(len(MIGRATIONS))
        return
    settings = Settings.load(os.environ)
    configure_logging(logging.INFO, settings.log_dir)
    if debug_enables_password_logging():
        # Fail closed before anything starts: Playwright's password
        # logging must never run next to the vault.
        logger.error("debug_pw_refused")
        raise SystemExit(1)
    report_settings(settings)
    ensure_private_data_dir(settings.data_dir)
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
