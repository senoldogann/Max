"""Shared message and provider execution for chat and scheduled work."""

import asyncio
import logging
from collections.abc import Callable, Coroutine, Generator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Literal

from maxd.agent.prompt import BASE_SYSTEM_PROMPT, build_system_prompt
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.api.text_job import TextJob, run_text_job
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.service import DesktopError
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, Provider, TextDelta
from maxd.schedules.due import DueSlot
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.run_queue import MessageRun, enqueue

logger = logging.getLogger(__name__)

#: The message that ends a run the owner stopped.
STOPPED_MESSAGE = "Stopped by the owner."

#: What stopping one run found: stopped, unknown id, or already finished.
StopOutcome = Literal["stopped", "unknown", "finished"]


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
    broker: ApprovalBroker,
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
        finally:
            broker.end_run(run.run_id)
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
        broker: ApprovalBroker,
    ) -> None:
        self.settings = settings
        self.provider = provider
        self.tasks: set[asyncio.Task[None]] = set()
        self._run_tasks: dict[str, asyncio.Task[None]] = {}
        self._desktop_ready = desktop_ready
        self._access = access
        self._broker = broker

    def _task_done(self, task: asyncio.Task[None]) -> None:
        """Drop a finished run task from both indexes."""
        self.tasks.discard(task)
        for run_id, owned in list(self._run_tasks.items()):
            if owned is task:
                del self._run_tasks[run_id]
                return

    async def stop(self, run_id: str) -> StopOutcome:
        """Stop one in-flight run: cancel its task, then end it once.

        The run task is the only writer of natural terminal events, so
        once the cancelled task is dead its status is final: a run that
        finished while the stop was handled reports ``finished`` instead
        of growing a second terminal event. Cancelling the task also ends
        the provider stream, which kills the provider child process.
        """
        run_store = RunStore(self.settings.database_path)
        run = run_store.get_run(run_id)
        if run is None:
            return "unknown"
        if run.status in ("done", "error"):
            return "finished"
        task = self._run_tasks.get(run_id)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if run_store.try_interrupt_run(run_id, STOPPED_MESSAGE):
            return "stopped"
        return "finished"

    async def stop_all(self) -> list[str]:
        """Stop every in-flight run and return the stopped ids, oldest first.

        This ends runs; it does not pause schedules, so a stopped schedule
        still fires at its next slot.
        """
        stopped: list[str] = []
        for run in RunStore(self.settings.database_path).list_in_flight():
            if await self.stop(run.id) == "stopped":
                stopped.append(run.id)
        return stopped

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
        self._track(
            run.id,
            _execute_run(
                self.settings, self.provider, self._access, self._broker, run, history, failure
            ),
        )
        return run.id

    def _track(self, run_id: str, work: Coroutine[None, None, None]) -> None:
        task = asyncio.create_task(work)
        self.tasks.add(task)
        self._run_tasks[run_id] = task
        task.add_done_callback(self._task_done)

    def text_job(self, job: TextJob) -> str | None:
        """Launch a visible no-tools job with a private input and validated output."""
        if self.provider is None:
            return None
        path = self.settings.database_path
        chat = ConversationStore(path).create_conversation(job.title)
        run = enqueue(
            path, MessageRun(chat.id, job.title, self.settings.provider, "ask_risky", None)
        )
        if run is None:
            return None
        self._track(run.id, run_text_job(RunStore(path), run, self.provider, job))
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
