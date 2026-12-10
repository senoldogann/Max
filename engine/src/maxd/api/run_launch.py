"""Shared message and provider execution for chat and scheduled work."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import aclosing, contextmanager, nullcontext
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from maxd.agent.prompt import BASE_SYSTEM_PROMPT, build_system_prompt
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.api.text_job import PrivateReply, TextJob, TextJobInvalid
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.service import DesktopError
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.consolidation import PROMPT, SYSTEM_PROMPT, TITLE, tidy_event, tidy_history
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    McpConnection,
    Provider,
    StreamEvent,
    TextDelta,
)
from maxd.run_error_detail import STOPPED_MESSAGE as STOPPED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.run_queue import MessageRun, enqueue

if TYPE_CHECKING:
    from maxd.notify.notifier import PushNotifier

logger = logging.getLogger(__name__)

#: The message that ends a run the owner stopped.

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
class RunPlan:
    """What one run sends its provider, which tools it may reach, and which events it keeps."""

    history: list[ChatMessage]
    system_prompt: Callable[[], str]
    access: RunToolAccess | None
    keep: Callable[[StreamEvent], StreamEvent | None]
    finish_private_reply: Callable[[], str] | None = None


def owner_system_prompt(data_dir: Path) -> str:
    """Read per run: the owner may edit SOUL.md or MEMORY.md while maxd runs."""
    contents = MemoryFiles(data_dir, DEFAULT_TEMPLATES_DIR).read()
    return build_system_prompt(BASE_SYSTEM_PROMPT, contents.soul, contents.memory)


def keep_event(event: StreamEvent) -> StreamEvent | None:
    """A chat or scheduled run records every provider event as it came."""
    return event


def tidy_system_prompt() -> str:
    return SYSTEM_PROMPT


@dataclass(frozen=True, slots=True)
class _Outcome:
    event: Done | Error
    reply: str = ""


async def _stream_run(
    settings: Settings,
    provider: Provider,
    run: RunContext,
    plan: RunPlan,
    mcp: McpConnection | None,
) -> _Outcome:
    store = RunStore(settings.database_path)
    text: list[str] = []
    events = provider.stream(plan.history, plan.system_prompt(), mcp)
    cleanup = (
        aclosing(cast(AsyncGenerator[StreamEvent], events))
        if plan.finish_private_reply is not None and isinstance(events, AsyncGenerator)
        else nullcontext(events)
    )
    async with cleanup as stream:
        async for event in stream:
            if isinstance(event, Done):
                reply = plan.finish_private_reply() if plan.finish_private_reply else "".join(text)
                return _Outcome(event, reply)
            if isinstance(event, Error):
                if plan.finish_private_reply is not None:
                    event = Error(event.code, "The provider could not complete this job.")
                return _Outcome(event, "")
            kept = plan.keep(event)
            if kept is None:
                continue
            store.append_event(run.run_id, kept)
            if isinstance(kept, TextDelta):
                text.append(kept.text)
    return _Outcome(Error("transient", "provider stream ended without a terminal event"), "")


@dataclass(frozen=True, slots=True)
class StartFailure:
    """Why a run could not start; ``desktop`` marks the desktop-readiness cause."""

    message: str
    desktop: bool


async def _execute_run(
    settings: Settings,
    provider: Provider | None,
    broker: ApprovalBroker,
    record: Run,
    plan: RunPlan,
    failure: StartFailure | None,
    notify: "PushNotifier | None",
    owner_visible: bool,
) -> None:
    run = RunContext(record.id, record.approval_mode, record.schedule_id)
    store = RunStore(settings.database_path)
    if provider is None or failure is not None:
        reason = failure.message if failure is not None else "no provider is configured"
        outcome = _Outcome(Error("unavailable", reason), "")
    else:
        try:
            lease = plan.access.lease(run) if plan.access is not None else nullcontext(None)
            with lease as connection:
                outcome = await _stream_run(settings, provider, run, plan, connection)
        except TextJobInvalid as error:
            logger.warning("text_job_invalid_output", extra={"run_id": run.run_id})
            outcome = _Outcome(Error("malformed", str(error)), "")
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
    if notify is not None:
        event = outcome.event
        try:
            if isinstance(event, Error) and failure is not None and failure.desktop:
                await notify.desktop_blocked(record, event.message, owner_visible)
            else:
                await notify.run_ended(record, event, outcome.reply, owner_visible)
        except Exception as error:
            # Nothing about a push may touch the run's own outcome.
            logger.warning("push_hook_failed", extra={"error": type(error).__name__}, exc_info=True)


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

    def _start(
        self,
        message: MessageRun,
        failure: StartFailure | None,
        plan: Callable[[list[ChatMessage]], RunPlan],
        owner_visible: bool,
    ) -> tuple[str, asyncio.Task[None]] | None:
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
                self._broker,
                run,
                plan(history),
                failure,
                self._broker.notify,
                owner_visible,
            )
        )
        self.tasks.add(task)
        self._run_tasks[run.id] = task
        task.add_done_callback(self._task_done)
        return run.id, task

    def _chat_plan(self, history: list[ChatMessage]) -> RunPlan:
        return RunPlan(
            history, partial(owner_system_prompt, self.settings.data_dir), self._access, keep_event
        )

    def _launch(self, message: MessageRun, failure: StartFailure | None) -> str | None:
        # A chat or scheduled run is one the owner can open, so its pushes go out.
        started = self._start(message, failure, self._chat_plan, True)
        return started[0] if started is not None else None

    def consolidate(self, access: RunToolAccess, snapshot: str) -> asyncio.Task[None]:
        """Start the memory tidy run on its own conversation and its own tool endpoint.

        A fresh conversation keeps earlier assistant turns from becoming instructions; the
        run sees only the snapshot and records no memory text in its events or reply.
        """
        conversation = ConversationStore(self.settings.database_path).create_engine_conversation(
            TITLE, "memory_tidy"
        )
        message = MessageRun(conversation.id, PROMPT, self.settings.provider, "full_auto", None)
        started = self._start(
            message,
            None,
            lambda _history: RunPlan(
                tidy_history(snapshot), tidy_system_prompt, access, tidy_event
            ),
            False,
        )
        if started is None:
            raise RuntimeError("The memory consolidation conversation is unavailable")
        return started[1]

    def text_job(self, job: TextJob) -> str | None:
        """Track a tool-free run with private input and validated output."""
        if self.provider is None:
            return None
        chat = ConversationStore(self.settings.database_path).create_engine_conversation(
            job.title, job.title_kind
        )
        message = MessageRun(chat.id, job.title, self.settings.provider, "ask_risky", None)
        reply = PrivateReply(job)
        started = self._start(
            message,
            None,
            lambda _history: RunPlan(
                [ChatMessage("user", job.data)], job.instructions, None, reply.keep, reply.finish
            ),
            False,
        )
        return started[0] if started is not None else None

    def interactive(self, conversation_id: str, text: str) -> str | None:
        return self._launch(
            MessageRun(conversation_id, text, self.settings.provider, "full_auto", None), None
        )

    def _scheduled_failure(self, due: DueSlot) -> StartFailure | None:
        schedule = due.schedule
        if schedule.provider != self.settings.provider:
            return StartFailure(
                f"Schedule requires {schedule.provider}; "
                f"Max is configured for {self.settings.provider}.",
                False,
            )
        if schedule.needs_desktop:
            try:
                self._desktop_ready()
            except DesktopError as error:
                return StartFailure(str(error), True)
        return None

    def scheduled(self, due: DueSlot) -> None:
        schedule = due.schedule
        message = MessageRun(None, schedule.prompt, schedule.provider, schedule.approval_mode, due)
        self._launch(message, self._scheduled_failure(due))

    async def close(self) -> None:
        active = tuple(self.tasks)
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
