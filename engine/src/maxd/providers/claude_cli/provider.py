"""The claude-subscription provider: the owner's own Claude Code CLI as a subprocess.

Personal use on the owner's Mac only, signed in with the owner's plan. One process per run;
the conversation travels in the prompt (see :func:`build_prompt`). ``ANTHROPIC_API_KEY`` is
removed from the child's environment so a stray key never moves the run onto API billing.
A used-up window ends the run with a ``quota`` error; nothing switches provider.
"""

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

from maxd.providers.base import ChatMessage, Done, Error, StreamEvent
from maxd.providers.claude_cli.parse import build_command, build_prompt, parse_stream_line

logger = logging.getLogger(__name__)

_LINE_LIMIT_BYTES = 16 * 1024 * 1024
_STDERR_TAIL_CHARS = 500
_HIDDEN_ENV = frozenset({"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"})


def _child_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key not in _HIDDEN_ENV}


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        process.kill()
        await process.wait()


class ClaudeSubscriptionProvider:
    """Streams a run from ``claude -p`` with Max's system prompt and no built-in tools."""

    def __init__(self, executable: Path, system_prompt: str, cwd: Path) -> None:
        self._command: list[str] = build_command(executable, system_prompt)
        self._cwd = cwd

    async def stream(self, messages: list[ChatMessage]) -> AsyncIterator[StreamEvent]:
        """Run the CLI on the conversation and yield its events until ``done`` or ``error``."""
        prompt: str = build_prompt(messages)
        process = await asyncio.create_subprocess_exec(
            *self._command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self._cwd,
            env=_child_env(),
            limit=_LINE_LIMIT_BYTES,
        )
        logger.info("claude_run_started", extra={"pid": process.pid, "turns": len(messages)})
        try:
            async for event in self._events(process, prompt):
                yield event
        finally:
            await _stop(process)

    async def _events(
        self, process: asyncio.subprocess.Process, prompt: str
    ) -> AsyncIterator[StreamEvent]:
        stdin, stdout, stderr = process.stdin, process.stdout, process.stderr
        if stdin is None or stdout is None or stderr is None:
            raise RuntimeError("claude subprocess was started without pipes")
        stderr_task: asyncio.Task[bytes] = asyncio.create_task(stderr.read())
        stdin.write(prompt.encode())
        await stdin.drain()
        stdin.close()
        async for raw in stdout:
            events: Sequence[StreamEvent] = parse_stream_line(raw.decode())
            for event in events:
                yield event
                if isinstance(event, Done | Error):
                    logger.info(
                        "claude_run_finished",
                        extra={"pid": process.pid, "outcome": type(event).__name__.lower()},
                    )
                    return
        code: int = await process.wait()
        tail: str = (await stderr_task).decode(errors="replace").strip()[-_STDERR_TAIL_CHARS:]
        logger.warning("claude_run_ended_early", extra={"pid": process.pid, "exit_code": code})
        yield Error(
            code="transient",
            message=f"claude exited with code {code} before finishing: {tail or 'no output'}",
        )
