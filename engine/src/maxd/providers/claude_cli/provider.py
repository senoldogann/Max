"""The claude-subscription provider: the owner's own Claude Code CLI as a subprocess.

Personal use on the owner's Mac only, signed in with the owner's plan. One process per run;
the conversation travels on stdin (see :func:`build_input`). ``ANTHROPIC_API_KEY`` is
removed from the child's environment so a stray key never moves the run onto API billing.
A used-up window ends the run with a ``quota`` error; nothing switches provider.
"""

import asyncio
import logging
import os
import re
import tempfile
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from contextlib import aclosing, suppress
from dataclasses import replace
from pathlib import Path

from maxd.attachments.render import new_nonce
from maxd.model_choice import ModelChoice
from maxd.private_data import SYSTEM_PROMPT_FILE_PREFIX, SYSTEM_PROMPT_FILE_SUFFIX
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, ProviderEvent, ToolCall
from maxd.providers.claude_cli.input import build_input
from maxd.providers.claude_cli.parse import (
    MCP_TOKEN_ENV,
    MCP_WAIT_MS,
    MINIMUM_CLAUDE_VERSION,
    SUBAGENT_TOOL,
    ReplyStream,
    build_command,
    format_cli_version,
    parse_cli_version,
)
from maxd.providers.user_input import has_skill_input

logger = logging.getLogger(__name__)

_LINE_LIMIT_BYTES = 16 * 1024 * 1024
#: Input preparations at once (task 725), bounding base64/JSON copies in flight.
_INPUT_PREP_SLOTS = 2
_STDERR_TAIL_CHARS = 500
_VERSION_TIMEOUT_SECONDS = 10
_HIDDEN_ENV = frozenset({"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "MAX_OPENCODE_GO_KEY"})
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+")
_SLASH_LEADING = re.compile(r"^[\s\ufeff]*/")


def child_env(connection: McpConnection | None) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in _HIDDEN_ENV and key != MCP_TOKEN_ENV
    }
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
    # Sub-agents run in the foreground (task 547). In the background (the CLI's
    # default in 2.1.347) the main agent ends its turn at once, the stream carries a
    # ``result`` before the sub-agent is done, and the run would end there and kill it.
    env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"
    if connection is not None:
        # Defer rarely used MCP definitions out of the prompt (task 343): pin tool
        # search on for Max's runs instead of inheriting whatever the owner's shell
        # set. An unsupported model still falls back to loading definitions upfront.
        env["ENABLE_TOOL_SEARCH"] = "true"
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


def built_in_tools(mcp: McpConnection | None) -> tuple[str, ...]:
    """The CLI's own tools a run may use besides ``ToolSearch``: sub-agents (task 547),
    only for a run whose tool access offers them (a chat, scheduled, hook or resume run).
    A sub-agent inherits the run's tools; the memory tidy run and a skill run get none,
    and a tool-free text job has no access at all."""
    return (SUBAGENT_TOOL,) if mcp is not None and mcp.sub_agents else ()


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


async def _cli_version(executable: Path) -> tuple[int, int, int] | None:
    """The installed CLI's version, or ``None`` when it cannot be read.

    A missing or hanging executable, or output with no version in it, is not a refusal:
    the run itself fails on its own terms. Only a version that parses and is too old
    refuses the provider.
    """
    try:
        process = await asyncio.create_subprocess_exec(
            str(executable),
            "--version",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except OSError:
        return None
    try:
        async with asyncio.timeout(_VERSION_TIMEOUT_SECONDS):
            output, _ = await process.communicate()
    except TimeoutError:
        process.kill()
        await process.wait()
        return None
    return parse_cli_version(output.decode(errors="replace"))


def _version_error(version: tuple[int, int, int]) -> Error:
    """The refusal for a CLI below the minimum: one actionable line."""
    return Error(
        "unavailable",
        f"claude {format_cli_version(version)} is too old for Max; "
        f"update Claude Code to {format_cli_version(MINIMUM_CLAUDE_VERSION)} or newer "
        "with `claude update` and try again",
    )


def _prepare_input(messages: Sequence[ChatMessage], nonce: str) -> tuple[bool, bytes]:
    """Whether stdin is stream JSON, and its bytes; runs off the loop (task 725).

    Base64, JSON and the encode blocked the loop for the size of the files;
    only the bytes return, so the stdin string drops in this thread.
    """
    prompt = build_input(messages, nonce)
    text = prompt.stdin
    if not prompt.stream_json and _SLASH_LEADING.match(text):
        text = "User message (literal text):\n" + text
    return prompt.stream_json, text.encode()


class ClaudeSubscriptionProvider:
    """Streams a run from ``claude -p`` with Max's system prompt, Max's MCP tools and,
    when the run's access allows it, the CLI's own web search and sub-agents; no other
    built-in tool."""

    def __init__(self, executable: Path, cwd: Path) -> None:
        self._executable = executable
        self._cwd = cwd
        # The version read for one (mtime, size) of the executable. Starting the CLI
        # just to read its version costs a node start-up, so a run reads it again only
        # after `claude update` replaced the file.
        self._version_cache: tuple[tuple[float, int], tuple[int, int, int]] | None = None
        self._input_prep_slots = asyncio.Semaphore(_INPUT_PREP_SLOTS)

    async def _version(self) -> tuple[int, int, int] | None:
        try:
            stat = self._executable.resolve().stat()
        except OSError:
            return await _cli_version(self._executable)
        stamp = (stat.st_mtime, stat.st_size)
        if self._version_cache is not None and self._version_cache[0] == stamp:
            return self._version_cache[1]
        version = await _cli_version(self._executable)
        if version is not None:
            self._version_cache = (stamp, version)
        return version

    async def _prepare(self, messages: list[ChatMessage]) -> tuple[bool, bytes]:
        """``_prepare_input`` in a thread, at most ``_INPUT_PREP_SLOTS`` at once.

        The slot frees from the done callback: cancelling is prompt and
        cannot admit a third preparation while the thread still runs.
        """
        await self._input_prep_slots.acquire()
        task = asyncio.ensure_future(
            asyncio.to_thread(_prepare_input, tuple(messages), new_nonce())
        )

        def release(done: asyncio.Task[tuple[bool, bytes]]) -> None:
            self._input_prep_slots.release()
            if not done.cancelled():
                done.exception()  # retrieved even if the waiter was cancelled

        task.add_done_callback(release)
        return await asyncio.shield(task)

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        """Run the CLI on the conversation and yield its events until ``done`` or ``error``."""
        stream_json, prompt_bytes = await self._prepare(messages)
        version = await self._version()
        if version is not None and version < MINIMUM_CLAUDE_VERSION:
            logger.error(
                "claude_version_too_old",
                extra={
                    "installed": format_cli_version(version),
                    "minimum": format_cli_version(MINIMUM_CLAUDE_VERSION),
                },
            )
            yield _version_error(version)
            return
        if version is None:
            logger.warning("claude_version_unchecked", extra={"executable": str(self._executable)})
        # cwd is the data dir: the prompt file lives there, private, for the run.
        prompt_file = _write_system_prompt_file(self._cwd, system_prompt)
        try:
            command = build_command(
                self._executable,
                prompt_file,
                mcp.url if mcp else None,
                choice,
                stream_json,
                built_in_tools=built_in_tools(mcp),
            )
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self._cwd,
                env=child_env(mcp),
                limit=_LINE_LIMIT_BYTES,
            )
            # The model and effort are the owner's choice, never a value guessed here.
            logger.info(
                "claude_run_started",
                extra={
                    "pid": process.pid,
                    "turns": len(messages),
                    "model": choice.model,
                    "effort": choice.effort,
                },
            )
            try:
                private = has_skill_input(messages[-1].text) or (
                    mcp is not None and mcp.private_diagnostics
                )
                async with aclosing(
                    self._events(process, prompt_bytes, mcp, private=private)
                ) as events:
                    async for event in events:
                        yield event
            finally:
                await _stop(process)
        finally:
            prompt_file.unlink(missing_ok=True)

    async def _events(
        self,
        process: asyncio.subprocess.Process,
        prompt_bytes: bytes,
        mcp: McpConnection | None,
        *,
        private: bool,
    ) -> AsyncGenerator[ProviderEvent]:
        stdin, stdout, stderr = process.stdin, process.stdout, process.stderr
        if stdin is None or stdout is None or stderr is None:
            raise RuntimeError("claude subprocess was started without pipes")
        stderr_task: asyncio.Task[bytes] = asyncio.create_task(stderr.read())
        reply_stream = ReplyStream()
        try:
            stdin.write(prompt_bytes)
            await stdin.drain()
            stdin.close()
            async for raw in stdout:
                try:
                    line = _redact_local_token(raw.decode(), mcp)
                    events = reply_stream.parse(line)
                except (UnicodeDecodeError, ValueError):
                    excerpt = (
                        "[withheld]"
                        if private
                        else _diagnostic(raw.decode(errors="replace"), mcp).strip()[:200]
                    )
                    logger.warning(
                        "claude_stream_malformed",
                        extra={"pid": process.pid, "line_excerpt": excerpt},
                    )
                    yield Error("malformed", f"Claude sent invalid stream data: {excerpt}")
                    return
                for event in events:
                    if isinstance(event, ToolCall) and event.name == "skill_propose":
                        private = True
                    if isinstance(event, Error):
                        message = (
                            "Claude could not finish this private request."
                            if private
                            else _diagnostic(event.message, mcp)
                        )
                        event = replace(event, message=message)
                    yield event
                    if isinstance(event, Done | Error):
                        logger.info(
                            "claude_run_finished",
                            extra={"pid": process.pid, "outcome": type(event).__name__.lower()},
                        )
                        return
            code = await process.wait()
            stderr_bytes = await stderr_task
            stderr_tail = (
                "[withheld]"
                if private
                else _diagnostic(stderr_bytes.decode(errors="replace"), mcp).strip()[
                    -_STDERR_TAIL_CHARS:
                ]
            )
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
