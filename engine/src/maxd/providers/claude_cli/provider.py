"""The claude-subscription provider: the owner's own Claude Code CLI as a subprocess.

Personal use on the owner's Mac only, signed in with the owner's plan. One process per run;
the conversation travels in the prompt (see :func:`build_prompt`). ``ANTHROPIC_API_KEY`` is
removed from the child's environment so a stray key never moves the run onto API billing.
A used-up window ends the run with a ``quota`` error; nothing switches provider.
"""

import asyncio
import logging
import os
import re
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing, suppress
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from maxd.providers.base import ChatMessage, Done, Error, StreamEvent
from maxd.providers.claude_cli.parse import (
    MCP_TOKEN_ENV,
    build_command,
    build_prompt,
    parse_stream_line,
)

logger = logging.getLogger(__name__)

_LINE_LIMIT_BYTES = 16 * 1024 * 1024
_STDERR_TAIL_CHARS = 500
_HIDDEN_ENV = frozenset({"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "MAX_OPENCODE_GO_KEY"})
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+")


@dataclass(frozen=True, slots=True)
class McpConnection:
    url: str
    token: str = field(repr=False)

    def __post_init__(self) -> None:
        parsed = urlsplit(self.url)
        if (
            parsed.scheme != "http"
            or parsed.hostname != "127.0.0.1"
            or parsed.username is not None
            or parsed.password is not None
            or not self.token
        ):
            raise ValueError("Max MCP requires a loopback URL and a private token")


def _child_env(connection: McpConnection | None) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in _HIDDEN_ENV and key != MCP_TOKEN_ENV
    }
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
    if connection is not None:
        env[MCP_TOKEN_ENV] = connection.token
        no_proxy = [env[key] for key in ("NO_PROXY", "no_proxy") if env.get(key)]
        bypass = ",".join(["127.0.0.1", *no_proxy])
        env["NO_PROXY"] = bypass
        env["no_proxy"] = bypass
    return env


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        process.kill()
        await process.wait()


class ClaudeSubscriptionProvider:
    """Streams a run from ``claude -p`` with Max's system prompt and no built-in tools."""

    def __init__(self, executable: Path, cwd: Path, mcp_connection: McpConnection | None) -> None:
        self._executable = executable
        self._mcp = mcp_connection
        self._cwd = cwd

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str
    ) -> AsyncIterator[StreamEvent]:
        """Run the CLI on the conversation and yield its events until ``done`` or ``error``."""
        prompt: str = build_prompt(messages)
        command = build_command(
            self._executable, system_prompt, self._mcp.url if self._mcp else None
        )
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self._cwd,
            env=_child_env(self._mcp),
            limit=_LINE_LIMIT_BYTES,
        )
        logger.info("claude_run_started", extra={"pid": process.pid, "turns": len(messages)})
        try:
            async with aclosing(self._events(process, prompt)) as events:
                async for event in events:
                    yield event
        finally:
            await _stop(process)

    def _redact_local_token(self, text: str) -> str:
        return text if self._mcp is None else text.replace(self._mcp.token, "[redacted]")

    def _diagnostic(self, text: str) -> str:
        return _BEARER.sub(r"\1[redacted]", self._redact_local_token(text))

    async def _events(
        self, process: asyncio.subprocess.Process, prompt: str
    ) -> AsyncGenerator[StreamEvent]:
        stdin, stdout, stderr = process.stdin, process.stdout, process.stderr
        if stdin is None or stdout is None or stderr is None:
            raise RuntimeError("claude subprocess was started without pipes")
        stderr_task: asyncio.Task[bytes] = asyncio.create_task(stderr.read())
        try:
            stdin.write(prompt.encode())
            await stdin.drain()
            stdin.close()
            async for raw in stdout:
                try:
                    line = self._redact_local_token(raw.decode())
                    events = parse_stream_line(line)
                except (UnicodeDecodeError, ValueError):
                    excerpt = self._diagnostic(raw.decode(errors="replace")).strip()[:200]
                    logger.warning(
                        "claude_stream_malformed",
                        extra={"pid": process.pid, "line_excerpt": excerpt},
                    )
                    yield Error("malformed", f"Claude sent invalid stream data: {excerpt}")
                    return
                for event in events:
                    if isinstance(event, Error):
                        event = Error(event.code, self._diagnostic(event.message))
                    yield event
                    if isinstance(event, Done | Error):
                        logger.info(
                            "claude_run_finished",
                            extra={"pid": process.pid, "outcome": type(event).__name__.lower()},
                        )
                        return
            code = await process.wait()
            stderr_tail = self._diagnostic((await stderr_task).decode(errors="replace")).strip()[
                -_STDERR_TAIL_CHARS:
            ]
            logger.warning(
                "claude_run_ended_early",
                extra={"pid": process.pid, "exit_code": code, "stderr_tail": stderr_tail},
            )
            yield Error(
                "transient",
                f"claude exited with code {code} before finishing: {stderr_tail or 'no output'}",
            )
        finally:
            if not stderr_task.done():
                stderr_task.cancel()
            with suppress(asyncio.CancelledError):
                await stderr_task
