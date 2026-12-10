"""Console entry point: run maxd on 127.0.0.1:8770."""

import logging
import os
import shutil
from pathlib import Path

import uvicorn

from maxd.agent.prompt import BASE_SYSTEM_PROMPT
from maxd.api import create_app
from maxd.json_logging import configure_logging
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.settings import Settings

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


def main() -> None:
    """Run the engine daemon."""
    configure_logging()
    settings = Settings.from_env()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    claude = _claude_executable()
    logger.info(
        "maxd_starting",
        extra={"host": settings.host, "port": settings.port, "claude": str(claude)},
    )
    provider = ClaudeSubscriptionProvider(
        executable=claude, system_prompt=BASE_SYSTEM_PROMPT, cwd=settings.data_dir
    )
    uvicorn.run(
        create_app(settings, provider),
        host=settings.host,
        port=settings.port,
        log_config=None,
    )
