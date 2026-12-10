"""Console entry point: run maxd on 127.0.0.1:8770."""

import asyncio
import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI

from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import FullAutoGate
from maxd.agent.tools.goals import GoalTools
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.memory import MemoryTools
from maxd.api import create_app, create_app_with_mcp
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import BrowserService
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopService
from maxd.json_logging import configure_logging
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.claude_cli import ClaudeSubscriptionProvider, McpConnection
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.secrets import Secrets
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.goals import GoalStore
from maxd.store.local_token import ensure_local_token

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


def provider_config(settings: Settings) -> ClaudeConfig | OpenCodeGoConfig:
    """Select provider configuration without starting a process or network client."""
    if settings.provider == "opencode-go":
        return OpenCodeGoConfig(settings.opencode_go_model)
    return ClaudeConfig(settings.data_dir)


async def _serve(settings: Settings, app: FastAPI) -> None:
    config = uvicorn.Config(
        app,
        host=settings.host,
        port=settings.port,
        log_config=None,
    )
    await uvicorn.Server(config).serve()


async def _run(settings: Settings, config: ClaudeConfig | OpenCodeGoConfig) -> None:
    if isinstance(config, OpenCodeGoConfig):
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            provider = OpenCodeGo(client, Secrets.system(), config.model, ())
            await _serve(settings, create_app(settings, provider))
        return
    claude = _claude_executable()
    browser = BrowserService(BrowserConfig.from_settings(settings))
    desktop, gate = DesktopService(MacDriver()), FullAutoGate()
    try:
        memory_files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
        registry = (
            BrowserTools(browser, gate)
            .registry()
            .combined(DesktopTools(desktop, gate).registry())
            .combined(GoalTools(GoalStore(settings.database_path)).registry())
            .combined(MemoryTools(memory_files, gate).registry())
        )
        mcp = LocalMcp(browser, registry)
        connection = McpConnection(f"http://127.0.0.1:{settings.port}{MCP_PATH}", mcp.token)
        claude_provider = ClaudeSubscriptionProvider(
            executable=claude,
            cwd=config.cwd,
            mcp_connection=connection,
        )
        await _serve(settings, create_app_with_mcp(settings, claude_provider, mcp))
    finally:
        await desktop.close()


def main() -> None:
    """Run the engine daemon."""
    settings = Settings.from_env()
    configure_logging(logging.INFO, settings.log_dir)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    token_store = DeviceTokenStore(settings.database_path)
    token_store.initialize()
    token_file = ensure_local_token(token_store, settings.data_dir)
    logger.info(
        "maxd_starting",
        extra={
            "host": settings.host,
            "port": settings.port,
            "provider": settings.provider,
            "local_token_file": str(token_file),
        },
    )
    asyncio.run(_run(settings, provider_config(settings)))
