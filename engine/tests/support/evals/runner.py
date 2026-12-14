"""The live tool-case runner: one case, one real provider run, the first tool call kept.

Max's real tool specs are served on a loopback MCP endpoint whose handlers execute
nothing, the case's conversation goes to the provider with the fixed system prompt
(:mod:`support.evals.surface`), and the run is closed at its first tool call. That
call is what :func:`support.evals.tool_cases.score` judges. Only a provider that
serves Max's tools can be evaluated: claude-subscription today.
"""

import asyncio
import os
import shutil
import socket
import tempfile
from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, aclosing, asynccontextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

import uvicorn
from starlette.applications import Starlette
from starlette.routing import Route

from maxd.agent.prompt import (
    base_system_prompt,
    chat_working_prompt,
    current_time_line,
    with_current_time,
)
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import CLI_DEFAULT, ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Error,
    McpConnection,
    Provider,
    ProviderEvent,
    ToolCall,
)
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.providers.claude_cli.parse import (
    MCP_TOKEN_ENV,
    MCP_WAIT_MS,
    WEB_SEARCH_TOOL,
    ReplyStream,
    build_command,
    build_prompt,
)
from maxd.settings import Settings
from support.evals.surface import FIXED_MOMENT, FIXED_ZONE, fixed_system_prompt, served_tools
from support.evals.tool_cases import ToolCase, Verdict, first_call, score
from support.waits import HANG_GUARD_SECONDS

#: How long one case may run before it counts as a hang. A first tool call comes
#: within one model turn; this only guards against a stuck process.
CASE_TIMEOUT_SECONDS = 180.0
#: What every tool answers during an eval: the call is observed, never run.
NOT_EXECUTED = "Eval run: tools are not executed."
#: Live evals spend the owner's subscription, so the marker alone never runs
#: them: this must also be set, like MAX_RUN_LIVE for the other live tests.
LIVE_ENV = "MAX_RUN_EVALS_LIVE"
LIVE_SKIP_REASON = f"set {LIVE_ENV}=1 to run live evals against the real provider"
#: One case runs this many times and passes when at least PASSING_RUNS pass:
#: a single run cannot tell a prompt regression from model variance.
REPEAT_RUNS = 3
PASSING_RUNS = 2
#: How Max's system prompt reaches the CLI: replacing Claude Code's own (what
#: the product does) or appended to it (what Dot did). The mode comparison
#: eval runs the cases both ways; the product mode does not change here.
PromptMode = Literal["replace", "append"]


class ProviderRunError(Exception):
    """The provider ended the run with an Error event: the CLI is missing, not
    signed in, rate-limited or the like. That is not a model regression, so it
    fails the live test by its own code and message, never as "no tool call"."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"provider error {code}: {message}")
        self.code = code
        self.message = message


def live_opted_in(environ: Mapping[str, str]) -> bool:
    """Whether live evals may spend the owner's subscription in this process."""
    return environ.get(LIVE_ENV) == "1"


async def _not_executed(run: RunContext, arguments: JsonObject) -> ToolResult:
    return ToolResult(NOT_EXECUTED, True)


def inert_registry(specs: Sequence[ToolSpec]) -> ToolRegistry:
    """``specs`` as served, each handler replaced by one that executes nothing."""
    return ToolRegistry([(spec, _not_executed) for spec in specs])


def eval_provider(environ: dict[str, str], cwd: Path, mode: PromptMode) -> Provider | str:
    """The configured provider when it can be evaluated, else why it cannot."""
    settings = Settings.from_env(environ)
    if settings.provider != "claude-subscription":
        return f"MAX_PROVIDER={settings.provider} serves no Max tools"
    found = environ.get("MAX_CLAUDE_PATH") or shutil.which("claude")
    if found is None or not Path(found).is_file():
        return "the Claude Code CLI is not installed (set MAX_CLAUDE_PATH or put claude on PATH)"
    if mode == "append":
        return AppendPromptProvider(executable=Path(found), cwd=cwd)
    return ClaudeSubscriptionProvider(executable=Path(found), cwd=cwd)


def append_command(
    executable: Path,
    prompt_file: Path,
    mcp_url: str | None,
    built_in_tools: Sequence[str],
) -> list[str]:
    """The product's CLI invocation with Max's prompt appended to Claude Code's
    own system prompt instead of replacing it; everything else is identical."""
    command = build_command(executable, prompt_file, mcp_url, built_in_tools, CLI_DEFAULT, False)
    return [
        "--append-system-prompt-file" if part == "--system-prompt-file" else part
        for part in command
    ]


class AppendPromptProvider:
    """The Claude CLI with Max's system prompt appended to its own, for the
    mode comparison eval only. The product provider replaces; this exists so
    the eval can answer which serves Max better without changing the product."""

    def __init__(self, executable: Path, cwd: Path) -> None:
        self._executable = executable
        self._cwd = cwd

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        handle, name = tempfile.mkstemp(dir=self._cwd, prefix="eval-prompt-", suffix=".md")
        prompt_file = Path(name)
        try:
            os.fchmod(handle, 0o600)
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(system_prompt)
            built_in = (WEB_SEARCH_TOOL,) if mcp is not None and mcp.web_search else ()
            command = append_command(
                self._executable, prompt_file, mcp.url if mcp else None, built_in
            )
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self._cwd,
                env=_append_child_env(mcp),
            )
            try:
                async for event in _append_events(process, build_prompt(messages)):
                    yield event
            finally:
                if process.returncode is None:
                    process.kill()
                await process.wait()
        finally:
            prompt_file.unlink(missing_ok=True)


def _append_child_env(mcp: McpConnection | None) -> dict[str, str]:
    """The product provider's child environment: no API key moves the run onto
    API billing, and the MCP token travels by environment, never argv."""
    hidden = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "MAX_OPENCODE_GO_KEY", MCP_TOKEN_ENV}
    env = {key: value for key, value in os.environ.items() if key not in hidden}
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
    if mcp is not None:
        env["ENABLE_TOOL_SEARCH"] = "true"
        env[MCP_TOKEN_ENV] = mcp.token
        env["MCP_TOOL_TIMEOUT"] = str(MCP_WAIT_MS)
        bypass = ",".join(["127.0.0.1", env.get("NO_PROXY", "")]).strip(",")
        env["NO_PROXY"] = bypass
        env["no_proxy"] = bypass
    return env


async def _append_events(
    process: asyncio.subprocess.Process, prompt: str
) -> AsyncGenerator[ProviderEvent]:
    stdin, stdout = process.stdin, process.stdout
    if stdin is None or stdout is None:
        raise RuntimeError("claude subprocess was started without pipes")
    stdin.write(prompt.encode())
    await stdin.drain()
    stdin.close()
    reply_stream = ReplyStream()
    async for raw in stdout:
        for event in reply_stream.parse(raw.decode(errors="replace")):
            yield event


def case_history(case: ToolCase) -> list[ChatMessage]:
    """The case's conversation as a run sends it: the latest turn carries the fixed time."""
    return with_current_time(list(case.history), current_time_line(FIXED_MOMENT, FIXED_ZONE))


@asynccontextmanager
async def _served(listener: socket.socket, mcp: LocalMcp) -> AsyncGenerator[None]:
    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncGenerator[None]:
        async with mcp.sessions.run():
            yield

    app = Starlette(routes=[Route(MCP_PATH, endpoint=mcp)], lifespan=lifespan)
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("the eval MCP server did not start")
                await asyncio.sleep(0.01)
        yield
    finally:
        server.should_exit = True
        await task


async def _first_call(events: AsyncIterator[ProviderEvent]) -> tuple[ToolCall, ...]:
    """The stream's first tool call, read until it arrives or the run ends."""
    cleanup: AbstractAsyncContextManager[AsyncIterator[ProviderEvent]] = (
        aclosing(cast(AsyncGenerator[ProviderEvent], events))
        if isinstance(events, AsyncGenerator)
        else nullcontext(events)
    )
    async with cleanup as stream:
        async for event in stream:
            if isinstance(event, Error):
                raise ProviderRunError(event.code, event.message)
            if isinstance(event, ToolCall):
                return (event,)
    return ()


async def run_case(provider: Provider, case: ToolCase, scratch: Path) -> tuple[ToolCall, ...]:
    """Send ``case`` to ``provider`` and return its first tool call (empty for none).

    The run is closed as soon as the call arrives, and the call is never executed.
    """
    browser = BrowserService(
        BrowserConfig(scratch / "profile", scratch / "runs", channel=None, headless=True),
        None,
        HANDOFF_KEEP_SECONDS,
    )
    mcp = LocalMcp(browser, inert_registry(served_tools()), RunTokens())
    system = fixed_system_prompt(
        chat_working_prompt(base_system_prompt("claude-subscription"), case.approval_mode)
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}{MCP_PATH}"
        token = mcp.tokens.mint(
            RunContext(
                f"eval-{case.id}",
                case.approval_mode,
                None,
                "fixture-chat",
                ConversationTaint(False),
            )
        )
        connection = McpConnection(url, token, web_search=True)
        async with _served(listener, mcp), asyncio.timeout(CASE_TIMEOUT_SECONDS):
            events = provider.stream(case_history(case), system, connection, CLI_DEFAULT)
            return await _first_call(events)


@dataclass(frozen=True, slots=True)
class CaseReport:
    """One case's repeated outcomes: every run's verdict, in run order."""

    case_id: str
    outcomes: tuple[Verdict, ...]

    @property
    def passed(self) -> bool:
        """Whether at least PASSING_RUNS of the runs passed."""
        return sum(outcome.passed for outcome in self.outcomes) >= PASSING_RUNS

    def describe(self) -> str:
        """The per-run outcomes, one line, for a failure message or a report."""
        runs = "; ".join(
            f"run {index + 1} {'passed' if outcome.passed else 'failed'}: {outcome.reason}"
            for index, outcome in enumerate(self.outcomes)
        )
        verdict = "passed" if self.passed else "failed"
        return f"{self.case_id} {verdict} ({PASSING_RUNS} of {REPEAT_RUNS} must pass): {runs}"


async def run_case_repeated(provider: Provider, case: ToolCase, scratch: Path) -> CaseReport:
    """``case`` REPEAT_RUNS times, each run scored on its first tool call.

    A provider error fails at once: repeating a broken CLI only spends more."""
    outcomes: list[Verdict] = []
    for index in range(REPEAT_RUNS):
        run_scratch = scratch / f"run-{index + 1}"
        run_scratch.mkdir(parents=True)
        calls = await run_case(provider, case, run_scratch)
        outcomes.append(score(case, first_call(calls)))
    return CaseReport(case.id, tuple(outcomes))


def live_environment() -> dict[str, str]:
    """The process environment, as the provider selection reads it."""
    return dict(os.environ)
