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
import tempfile
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing, suppress
from pathlib import Path

from maxd.private_data import SYSTEM_PROMPT_FILE_PREFIX, SYSTEM_PROMPT_FILE_SUFFIX
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent
from maxd.providers.claude_cli.parse import (
    MCP_TOKEN_ENV,
    MCP_WAIT_MS,
    WEB_SEARCH_TOOL,
    ReplyStream,
    build_command,
    build_prompt,
)

logger = logging.getLogger(__name__)

_LINE_LIMIT_BYTES = 16 * 1024 * 1024
_STDERR_TAIL_CHARS = 500
_HIDDEN_ENV = frozenset({"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "MAX_OPENCODE_GO_KEY"})
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+")


def _child_env(connection: McpConnection | None) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in _HIDDEN_ENV and key != MCP_TOKEN_ENV
    }
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
    if connection is not None:
        env[MCP_TOKEN_ENV] = connection.token
        env["MCP_TOOL_TIMEOUT"] = str(MCP_WAIT_MS)
        no_proxy = [env[key] for key in ("NO_PROXY", "no_proxy") if env.get(key)]
        bypass = ",".join(["127.0.0.1", *no_proxy])
        env["NO_PROXY"] = bypass
        env["no_proxy"] = bypass
    return env


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        process.kill()
        await process.wait()


def _redact_local_token(text: str, mcp: McpConnection | None) -> str:
    return text if mcp is None else text.replace(mcp.token, "[redacted]")


def _diagnostic(text: str, mcp: McpConnection | None) -> str:
    return _BEARER.sub(r"\1[redacted]", _redact_local_token(text, mcp))


def _built_in_tools(mcp: McpConnection | None) -> tuple[str, ...]:
    """The CLI's own tools a run may use: web search, only for a run whose tool access
    allows it. A tool-free text job has no access at all, so it gets none."""
    return (WEB_SEARCH_TOOL,) if mcp is not None and mcp.web_search else ()


def _write_system_prompt_file(directory: Path, system_prompt: str) -> Path:
    """The system prompt in a 0600 temp file in the data dir, for one run.

    It carries SOUL and MEMORY, so it never goes on argv; the caller deletes
    the file when the run ends.
    """
    handle, name = tempfile.mkstemp(
        dir=directory, prefix=SYSTEM_PROMPT_FILE_PREFIX, suffix=SYSTEM_PROMPT_FILE_SUFFIX
    )
    path = Path(name)
    try:
        os.fchmod(handle, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(system_prompt)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


class ClaudeSubscriptionProvider:
    """Streams a run from ``claude -p`` with Max's system prompt, Max's MCP tools and,
    when the run's access allows it, the CLI's own web search; no other built-in tool."""

    def __init__(self, executable: Path, cwd: Path) -> None:
        self._executable = executable
        self._cwd = cwd

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        """Run the CLI on the conversation and yield its events until ``done`` or ``error``."""
        prompt: str = build_prompt(messages)
        # cwd is the data dir: the prompt file lives there, private, for the run.
        prompt_file = _write_system_prompt_file(self._cwd, system_prompt)
        try:
            command = build_command(
                self._executable, prompt_file, mcp.url if mcp else None, _built_in_tools(mcp)
            )
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self._cwd,
                env=_child_env(mcp),
                limit=_LINE_LIMIT_BYTES,
            )
            logger.info("claude_run_started", extra={"pid": process.pid, "turns": len(messages)})
            try:
                async with aclosing(self._events(process, prompt, mcp)) as events:
                    async for event in events:
                        yield event
            finally:
                await _stop(process)
        finally:
            prompt_file.unlink(missing_ok=True)

    async def _events(
        self, process: asyncio.subprocess.Process, prompt: str, mcp: McpConnection | None
    ) -> AsyncGenerator[StreamEvent]:
        stdin, stdout, stderr = process.stdin, process.stdout, process.stderr
        if stdin is None or stdout is None or stderr is None:
            raise RuntimeError("claude subprocess was started without pipes")
        stderr_task: asyncio.Task[bytes] = asyncio.create_task(stderr.read())
        reply_stream = ReplyStream()
        try:
            stdin.write(prompt.encode())
            await stdin.drain()
            stdin.close()
            async for raw in stdout:
                try:
                    line = _redact_local_token(raw.decode(), mcp)
                    events = reply_stream.parse(line)
                except (UnicodeDecodeError, ValueError):
                    excerpt = _diagnostic(raw.decode(errors="replace"), mcp).strip()[:200]
                    logger.warning(
                        "claude_stream_malformed",
                        extra={"pid": process.pid, "line_excerpt": excerpt},
                    )
                    yield Error("malformed", f"Claude sent invalid stream data: {excerpt}")
                    return
                for event in events:
                    if isinstance(event, Error):
                        event = Error(event.code, _diagnostic(event.message, mcp))
                    yield event
                    if isinstance(event, Done | Error):
                        logger.info(
                            "claude_run_finished",
                            extra={"pid": process.pid, "outcome": type(event).__name__.lower()},
                        )
                        return
            code = await process.wait()
            stderr_tail = _diagnostic((await stderr_task).decode(errors="replace"), mcp).strip()[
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
