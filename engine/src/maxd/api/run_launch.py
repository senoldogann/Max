"""Shared message and provider execution for chat and scheduled work."""

import asyncio
import logging
from collections.abc import Callable, Generator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass

from maxd.agent.prompt import BASE_SYSTEM_PROMPT, build_system_prompt
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.desktop.service import DesktopError
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, Provider, TextDelta
from maxd.schedules.due import DueSlot
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.run_queue import MessageRun, enqueue

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RunToolAccess:
    url: str
    tokens: RunTokens

    @contextmanager
    def lease(self, run: RunContext) -> Generator[McpConnection]:
        token = self.tokens.mint(run)
        try:
            yield McpConnection(self.url, token)
        finally:
            self.tokens.revoke(token)


@dataclass(frozen=True, slots=True)
class _Outcome:
    event: Done | Error
    reply: str = ""


async def _stream_run(
    settings: Settings,
    provider: Provider,
    run: RunContext,
    history: list[ChatMessage],
    mcp: McpConnection | None,
) -> _Outcome:
    store = RunStore(settings.database_path)
    text: list[str] = []
    # Read per run: the owner may edit SOUL.md or MEMORY.md while maxd runs.
    contents = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).read()
    system_prompt = build_system_prompt(BASE_SYSTEM_PROMPT, contents.soul, contents.memory)
    async for event in provider.stream(history, system_prompt, mcp):
        if isinstance(event, Done):
            return _Outcome(event, "".join(text))
        if isinstance(event, Error):
            return _Outcome(event, "")
        store.append_event(run.run_id, event)
        if isinstance(event, TextDelta):
            text.append(event.text)
    return _Outcome(Error("transient", "provider stream ended without a terminal event"), "")


async def _execute_run(
    settings: Settings,
    provider: Provider | None,
    access: RunToolAccess | None,
    record: Run,
    history: list[ChatMessage],
    failure: str | None,
) -> None:
    run = RunContext(record.id, record.approval_mode, record.schedule_id)
    store = RunStore(settings.database_path)
    if provider is None or failure is not None:
        outcome = _Outcome(Error("unavailable", failure or "no provider is configured"), "")
    else:
        try:
            with access.lease(run) if access is not None else nullcontext(None) as connection:
                outcome = await _stream_run(settings, provider, run, history, connection)
        except Exception as error:
            # Provider failures may include prompt data or credentials in their text.
            kind = type(error).__name__
            safe = RuntimeError(f"Provider failure: {kind}")
            logger.error(
                "run_failed",
                extra={"run_id": run.run_id, "error": kind},
                exc_info=(RuntimeError, safe, error.__traceback__),
            )
            outcome = _Outcome(Error("transient", "provider failed"), "")
    # Never publish a terminal event while its tool token is still authorized.
    if outcome.reply:
        ConversationStore(settings.database_path).add_message(
            record.conversation_id, "assistant", outcome.reply
        )
    store.append_event(run.run_id, outcome.event)
    store.finish_run(run.run_id, "done" if isinstance(outcome.event, Done) else "error")


class RunLauncher:
    def __init__(
        self,
        settings: Settings,
        provider: Provider | None,
        desktop_ready: Callable[[], None],
        access: RunToolAccess | None,
    ) -> None:
        self.settings = settings
        self.provider = provider
        self.tasks: set[asyncio.Task[None]] = set()
        self._desktop_ready = desktop_ready
        self._access = access

    def _launch(self, message: MessageRun, failure: str | None) -> str | None:
        run = enqueue(self.settings.database_path, message)
        if run is None:
            return None
        history = [
            ChatMessage(role=item.role, text=item.text)
            for item in ConversationStore(self.settings.database_path).list_messages(
                run.conversation_id
            )
        ]
        task = asyncio.create_task(
            _execute_run(
                self.settings,
                self.provider,
                self._access,
                run,
                history,
                failure,
            )
        )
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return run.id

    def interactive(self, conversation_id: str, text: str) -> str | None:
        return self._launch(
            MessageRun(conversation_id, text, self.settings.provider, "full_auto", None), None
        )

    def _scheduled_error(self, due: DueSlot) -> str | None:
        schedule = due.schedule
        if schedule.provider != self.settings.provider:
            return (
                f"Schedule requires {schedule.provider}; "
                f"Max is configured for {self.settings.provider}."
            )
        if schedule.approval_mode == "ask_risky":
            return (
                "Scheduled work that requires approvals is not available yet. No action was taken."
            )
        if schedule.needs_desktop:
            try:
                self._desktop_ready()
            except DesktopError as error:
                return str(error)
        return None

    def scheduled(self, due: DueSlot) -> None:
        schedule = due.schedule
        message = MessageRun(None, schedule.prompt, schedule.provider, schedule.approval_mode, due)
        self._launch(message, self._scheduled_error(due))

    async def close(self) -> None:
        active = tuple(self.tasks)
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
