"""Launch chat, scheduled and private runs and manage their lifetimes."""

import asyncio
import logging
from collections.abc import Callable
from functools import partial
from typing import Literal

from maxd.api.run_execute import (
    FinalizeRun,
    RunPlan,
    StartFailure,
    execute_run,
    finish_existing_run,
    keep_event,
    owner_system_prompt,
    tidy_system_prompt,
)
from maxd.api.run_execute import (
    RunToolAccess as RunToolAccess,
)
from maxd.api.run_tabs import RunTabCloser, RunTabs
from maxd.api.text_job import PrivateReply, TextJob
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.service import DesktopError
from maxd.memory.consolidation import PROMPT, TITLE, tidy_event, tidy_history
from maxd.providers.base import ChatMessage, Error, Provider
from maxd.run_error_detail import INTERRUPTED_MESSAGE
from maxd.run_error_detail import STOPPED_MESSAGE as STOPPED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.chat_queue import (
    accept_chat_message,
    claim_next_chat_message,
    finish_chat_message,
    waiting_chats,
)
from maxd.store.run_queue import MessageRun, enqueue

logger = logging.getLogger(__name__)
StopOutcome = Literal["stopped", "unknown", "finished"]

#: A scheduled run that has not finished within this limit is stopped like
#: a user Stop. Wall clock from the run's start, approval waits included.
#: Chat runs have no watchdog.
SCHEDULED_RUN_LIMIT_MINUTES = 30
SCHEDULED_RUN_LIMIT_SECONDS = SCHEDULED_RUN_LIMIT_MINUTES * 60


def timed_out_message(minutes: int) -> str:
    return f"Timed out: the scheduled run did not finish within {minutes} minutes."


class EngineClosing(Exception):
    """No more new chat work is accepted during shutdown."""


class QueuedStartFailed(Exception):
    """A claim failed to spawn and the run was recorded as interrupted."""


class RunLauncher:
    def __init__(
        self,
        settings: Settings,
        provider: Provider | None,
        desktop_ready: Callable[[], None],
        access: RunToolAccess | None,
        broker: ApprovalBroker,
        scheduled_limit_seconds: float,
        tabs: RunTabs | None = None,
    ) -> None:
        self.settings = settings
        self.provider = provider
        self.tasks: set[asyncio.Task[None]] = set()
        self._run_tasks: dict[str, asyncio.Task[None]] = {}
        self._desktop_ready = desktop_ready
        self._access = access
        self._broker = broker
        self._scheduled_limit_seconds = scheduled_limit_seconds
        self._tabs = RunTabCloser(tabs)
        self._watchdogs: dict[str, asyncio.Task[None]] = {}
        self._timing_out: set[str] = set()
        self._closing = False
        self._stopping_all = 0
        self._blocked_logged: set[tuple[str, str]] = set()

    def _task_done(self, run: Run, task: asyncio.Task[None]) -> None:
        self.tasks.discard(task)
        if self._run_tasks.get(run.id) is task:
            del self._run_tasks[run.id]
        # A watchdog that already fired is ending this run itself; cancelling
        # it here would stop it before it writes the terminal event.
        watchdog = self._watchdogs.get(run.id)
        if watchdog is not None and run.id not in self._timing_out:
            watchdog.cancel()
        if not task.cancelled() and task.exception() is not None:
            logger.error("run_task_failed", extra={"run_id": run.id})
            RunStore(self.settings.database_path).try_interrupt_run(run.id, INTERRUPTED_MESSAGE)
        self._tabs.close(run.id)
        if not task.cancelled():
            self._advance(run.conversation_id)

    async def stop(self, run_id: str) -> StopOutcome:
        """Stop one in-flight run at the owner's request."""
        return await self._end(run_id, Error(code="interrupted", message=STOPPED_MESSAGE))

    async def _end(self, run_id: str, event: Error) -> StopOutcome:
        """Cancel one in-flight run's task, then end it once with ``event``.

        The run task is the only writer of natural terminal events, so
        once the cancelled task is dead its status is final: a run that
        finished while the stop was handled reports ``finished`` instead
        of growing a second terminal event. Cancelling the task also ends
        the provider stream, which kills the provider child process, and
        the tool token is revoked as the run unwinds. A user Stop and the
        scheduled watchdog share this path; only the terminal event
        differs.
        """
        run_store = RunStore(self.settings.database_path)
        run = await asyncio.to_thread(run_store.get_run, run_id)
        if run is None:
            return "unknown"
        if run.status in ("done", "error"):
            return "finished"
        task = self._run_tasks.get(run_id)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        else:
            # No live task to run the tab hook: close the run's tab here.
            self._tabs.close(run_id)
        if await asyncio.to_thread(run_store.try_end_run, run_id, event):
            self._advance(run.conversation_id)
            return "stopped"
        return "finished"

    def _watch(self, run_id: str) -> None:
        """Arm the scheduled-run watchdog for one run."""
        watchdog = asyncio.create_task(self._watchdog(run_id))
        self._watchdogs[run_id] = watchdog
        watchdog.add_done_callback(partial(self._watchdog_done, run_id))

    def _watchdog_done(self, run_id: str, watchdog: asyncio.Task[None]) -> None:
        if self._watchdogs.get(run_id) is watchdog:
            del self._watchdogs[run_id]
        self._timing_out.discard(run_id)
        if not watchdog.cancelled() and watchdog.exception() is not None:
            logger.error("run_watchdog_failed", extra={"run_id": run_id})

    async def _watchdog(self, run_id: str) -> None:
        await asyncio.sleep(self._scheduled_limit_seconds)
        self._timing_out.add(run_id)
        event = Error(code="timed_out", message=timed_out_message(SCHEDULED_RUN_LIMIT_MINUTES))
        await self._end(run_id, event)

    async def stop_all(self) -> list[str]:
        """Stop every in-flight run and return the stopped ids, oldest first.

        This ends runs; it does not pause schedules, so a stopped schedule
        still fires at its next slot.
        """
        stopped: list[str] = []
        self._stopping_all += 1
        try:
            for run in RunStore(self.settings.database_path).list_in_flight():
                if await self.stop(run.id) == "stopped":
                    stopped.append(run.id)
        finally:
            self._stopping_all -= 1
            self.resume_queue()
        return stopped

    def _spawn(
        self,
        run: Run,
        plan: RunPlan,
        failure: StartFailure | None,
        owner_visible: bool,
        finalize: FinalizeRun,
    ) -> asyncio.Task[None]:
        task = asyncio.create_task(
            execute_run(
                self.settings,
                self.provider,
                self._broker,
                run,
                plan,
                failure,
                self._broker.notify,
                owner_visible,
                finalize,
            )
        )
        self.tasks.add(task)
        self._run_tasks[run.id] = task
        task.add_done_callback(partial(self._task_done, run))
        return task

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
        try:
            history = [
                ChatMessage(role=item.role, text=item.text)
                for item in ConversationStore(self.settings.database_path).list_messages(
                    run.conversation_id
                )
            ]
            return run.id, self._spawn(
                run, plan(history), failure, owner_visible, finish_existing_run
            )
        except Exception as error:
            # The run row is already committed as ``running``; without this
            # it would sit in flight until a restart recovered it. End it
            # with a reason the apps show, then let the caller see the
            # failure exactly as before.
            logger.error(
                "run_start_failed",
                extra={"run_id": run.id, "error_type": type(error).__name__},
            )
            RunStore(self.settings.database_path).try_interrupt_run(
                run.id, "maxd could not start this run"
            )
            raise

    def _chat_plan(self, history: list[ChatMessage]) -> RunPlan:
        prompt = partial(owner_system_prompt, self.settings.data_dir, self.settings.provider)
        return RunPlan(history, prompt, self._access, keep_event)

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

    def interactive(self, conversation_id: str, text: str, message_id: str | None) -> str | None:
        if self._closing:
            raise EngineClosing
        run_id = accept_chat_message(
            self.settings.database_path, conversation_id, text, self.settings.provider, message_id
        )
        if run_id is not None:
            self._advance(conversation_id)
        return run_id

    def _advance(self, conversation_id: str) -> None:
        if self._closing or self._stopping_all:
            return
        path = self.settings.database_path
        while (run := claim_next_chat_message(path, conversation_id)) is not None:
            try:
                self._start_claimed(run)
            except QueuedStartFailed as error:
                # The POST may already be durable. Report the incident in logs
                # and the run's terminal event, not as a failed admission.
                logger.error(
                    "chat_run_start_failed",
                    extra={"run_id": run.id, "error_type": type(error.__cause__).__name__},
                )
                continue
            return

    def _start_claimed(self, run: Run) -> None:
        try:
            self._start_queued_chat(run)
        except Exception as error:
            RunStore(self.settings.database_path).try_interrupt_run(
                run.id, "maxd could not start this reply"
            )
            raise QueuedStartFailed from error

    def _start_queued_chat(self, run: Run) -> None:
        history: list[ChatMessage] = []
        for message in ConversationStore(self.settings.database_path).list_messages(
            run.conversation_id
        ):
            # A waiting message stopped before its turn is history for the
            # owner, not a prompt the provider should execute in a later turn.
            if message.run_id is not None and not message.run_started:
                continue
            history.append(ChatMessage(message.role, message.text))
            if message.run_id == run.id and message.role == "user":
                break
        failure = (
            None
            if run.provider == self.settings.provider
            else StartFailure(
                f"Chat requires {run.provider}; Max is configured for {self.settings.provider}.",
                False,
            )
        )
        self._spawn(run, self._chat_plan(history), failure, True, finish_chat_message)

    def resume_queue(self) -> None:
        if not self._closing and not self._stopping_all:
            for chat in waiting_chats(self.settings.database_path):
                self._advance(chat)

    def _scheduled_failure(self, due: DueSlot) -> StartFailure | None:
        schedule = due.schedule
        if schedule.needs_desktop:
            try:
                self._desktop_ready()
            except DesktopError as error:
                return StartFailure(str(error), True)
        return None

    def scheduled(self, due: DueSlot) -> None:
        """Fire one due slot, unless its provider is not the configured one.

        A blocked schedule is skipped: no run is created and its slot is
        not consumed, so when the provider matches again the skipped slot
        runs at the next tick and a one-off schedule runs late rather than
        never. The reason reaches the owner as the schedule's
        ``blocked``; here it is logged once per schedule and
        provider per process, not once per tick.
        """
        schedule = due.schedule
        if schedule.provider != self.settings.provider:
            key = (schedule.id, schedule.provider)
            if key not in self._blocked_logged:
                self._blocked_logged.add(key)
                logger.warning(
                    "schedule_blocked",
                    extra={
                        "schedule_id": schedule.id,
                        "provider": schedule.provider,
                        "configured_provider": self.settings.provider,
                    },
                )
            return
        message = MessageRun(None, schedule.prompt, schedule.provider, schedule.approval_mode, due)
        run_id = self._launch(message, self._scheduled_failure(due))
        if run_id is None:
            # Edited or deleted between the scheduler's snapshot and the
            # claim; the slot is not consumed and the next tick retries.
            logger.info("schedule_claim_skipped", extra={"schedule_id": schedule.id})
            return
        self._watch(run_id)

    async def close(self) -> None:
        self._closing = True
        active = (*self.tasks, *self._watchdogs.values())
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
        await self._tabs.drain()
