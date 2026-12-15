"""Launch chat, scheduled and private runs and manage their lifetimes.

Collaborators hold the chat queue, scheduled runs, private runs, plans,
stop everything and shutdown. Store calls tests patch on this module are
looked up here at call time, so a patch still reaches the moved code.
"""

import asyncio
import logging
from collections.abc import Callable, ValuesView
from datetime import datetime
from functools import partial

from maxd.api.chat_advance import ChatAdvances
from maxd.api.go_run import GoTools
from maxd.api.run_chat_queue import ChatQueue, ChatSeams
from maxd.api.run_chat_queue import QueuedStartFailed as QueuedStartFailed
from maxd.api.run_crash import CrashEnding, FinalWriteFailed, crashed_run_event, end_crashed_run
from maxd.api.run_execute import FinalizeRun, RunPlan, StartFailure, execute_run
from maxd.api.run_execute import RunToolAccess as RunToolAccess
from maxd.api.run_execute import finish_existing_run as finish_existing_run
from maxd.api.run_feed import FeedOutcome, FeedRuns
from maxd.api.run_limits import RUN_LIMITS as RUN_LIMITS
from maxd.api.run_limits import RunKind, RunLimits
from maxd.api.run_plans import RunPlans
from maxd.api.run_private import PrivateRuns
from maxd.api.run_progress_stop import NoProgressStop
from maxd.api.run_scheduled import ScheduledRuns, scheduler_held
from maxd.api.run_shutdown import LauncherWork, wind_down
from maxd.api.run_stop import RunStopper
from maxd.api.run_stop_all import StopAll
from maxd.api.run_stop_all import StopAllIncomplete as StopAllIncomplete
from maxd.api.run_tabs import RunTabCloser, RunTabs
from maxd.api.run_watchdogs import RunWatchdogs, StopOutcome
from maxd.api.scheduled_queue import HookCall, ScheduledQueue
from maxd.api.scheduled_retry import ScheduledRetry
from maxd.api.text_job import TextJob
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import KeepAwake
from maxd.engine_closing import EngineClosing as EngineClosing
from maxd.erase_gate import EraseGate
from maxd.live.handoff import OwnerControl
from maxd.providers.base import ChatMessage, Error, Provider
from maxd.reply_to import ReplyTarget
from maxd.run_error_detail import STOPPED_MESSAGE as STOPPED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.secret_requests.broker import SecretBroker
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.chat_queue import SkillInvocation
from maxd.store.chat_queue import claim_next_chat_message as claim_next_chat_message
from maxd.store.chat_queue import finish_chat_message as finish_chat_message
from maxd.store.chat_queue import waiting_chats as waiting_chats
from maxd.store.run_queue import MessageRun, enqueue

logger = logging.getLogger(__name__)


class RunLauncher:
    def __init__(
        self,
        settings: Settings,
        provider: Provider | None,
        desktop_ready: Callable[[], None],
        access: RunToolAccess | None,
        broker: ApprovalBroker,
        limits: RunLimits,
        now: Callable[[], datetime],
        tabs: RunTabs | None,
        keep_awake: KeepAwake,
        secret_broker: SecretBroker | None = None,
        *,
        go_tools: GoTools | None = None,
        erase_gate: EraseGate | None = None,
        owner_control: OwnerControl | None = None,
    ) -> None:
        self.settings = settings
        self.provider = provider
        self._now = now
        self._run_tasks: dict[str, asyncio.Task[None]] = {}
        self._desktop_ready = desktop_ready
        self._broker = broker
        self._secret_broker = secret_broker
        self._tabs = RunTabCloser(tabs)
        self._keep_awake = keep_awake
        self._shutdown_cancelled: set[asyncio.Task[None]] = set()
        self.skills_enabled = False  # Only an explicit test harness may opt in.
        self._closing = False
        self._scheduler_held = partial(scheduler_held, settings.database_path)
        self._plans = RunPlans(settings, access, go_tools, now)
        # The advances no client retries go through here (see chat_advance).
        self.advances = ChatAdvances(
            lambda chat: self._chats.advance(chat),
            limits.advance_retry_seconds,
            lambda run_id: self._chats.end_failed_start(run_id),
        )
        self._scheduled = ScheduledQueue(
            limits.scheduled_concurrency,
            lambda item: self._schedules.launch_queued(item),
            self.stopping,
            self._scheduler_held,
        )
        self._retry = self._scheduled_retry(limits)
        self._schedules = self._scheduled_runs()
        self._stopper = RunStopper(
            settings.database_path,
            self._run_tasks.get,
            self._shutdown_cancelled.__contains__,
            self._tabs.close,
            self.advances.advance,
            self._schedules.watchdog_ended_schedule,
        )
        self._owner_control = owner_control
        self._watchdogs = RunWatchdogs(limits, self._end, owner_control)
        self._no_progress = NoProgressStop(
            settings.database_path, self._end, lambda: self._broker.notify
        )
        self._chats = self._chat_queue()
        self.stops = self._stop_everything()
        self._private = PrivateRuns(settings, provider, self._start)
        self._feed = FeedRuns(settings, self._plans, self._start, lambda: self.stops.stopping)
        #: Up while the owner's erase runs: nothing starts (recheck-386-r2).
        self.erase_gate = erase_gate if erase_gate is not None else EraseGate()
        self.erase_gate.on_lowered(self._resume_after_erase)

    def _resume_after_erase(self) -> None:
        """Resume the queues once the erase gate lowers, but keep a chat a
        failed stop everything held held (recheck-386-r3)."""
        held = self.stops.held_chats
        if held is None:
            # The stop could not read its snapshot: resuming no chat starts
            # nothing the failed stop meant to keep held (task 587).
            self._after_resume()
            return
        self._chats.resume_except(held, 1)

    def _scheduled_retry(self, limits: RunLimits) -> ScheduledRetry:
        return ScheduledRetry(
            self.settings.database_path,
            self.settings.provider,
            limits.scheduled_retry_seconds,
            limits.scheduled_concurrency,
            self.advances.advance,
            self.stopping,
            self._now,
        )

    def _stop_everything(self) -> StopAll:
        return StopAll(
            self.settings.database_path,
            lambda run_id: self.stop(run_id),
            self._chats.hold,
            self._chats.forget_held,
            self.advances.cancel,
            self._chats.resume_except,
            self._scheduled.take_waiting,
        )

    def _scheduled_runs(self) -> ScheduledRuns:
        return ScheduledRuns(
            self.settings,
            self._now,
            self._desktop_ready,
            self._broker,
            self._scheduled,
            self.advances,
            self._scheduler_held,
            self._plans,
            self._start,
            self._spawn,
            lambda: finish_existing_run,
        )

    def _chat_queue(self) -> ChatQueue:
        return ChatQueue(
            self.settings,
            self._plans,
            self.advances,
            self._scheduled,
            self.stopping,
            self._scheduler_held,
            lambda: self.skills_enabled,
            self._spawn,
            self._schedules.start_claimed_schedule,
            self._after_resume,
            ChatSeams(
                lambda path, chat, scheduled: claim_next_chat_message(
                    path, chat, include_scheduled=scheduled
                ),
                lambda path: waiting_chats(path),
                lambda: finish_chat_message,
            ),
        )

    def is_active(self, run_id: str) -> bool:
        """Whether ``run_id`` has a run task still executing."""
        return run_id in self._run_tasks

    @property
    def tasks(self) -> ValuesView[asyncio.Task[None]]:
        """The runs still in flight, as a read-only view of the one task map."""
        return self._run_tasks.values()

    def stopping(self) -> bool:
        return self._closing or self.stops.stopping or self.erase_gate.up

    def _task_done(self, run: Run, task: asyncio.Task[None]) -> None:
        shutdown_cancelled = task in self._shutdown_cancelled
        self._shutdown_cancelled.discard(task)
        if self._run_tasks.get(run.id) is task:
            del self._run_tasks[run.id]
        self._watchdogs.disarm(run.id)
        try:
            if not task.cancelled() and (error := task.exception()) is not None:
                logger.error("run_task_failed", extra={"run_id": run.id}, exc_info=error)
                # A stop or watchdog finalization in flight writes the
                # ending itself, after this callback; a shutdown cancel
                # writes none, so the crash path ends that row. Anything
                # else is a crash nobody asked for. The event says which.
                ending: CrashEnding = (
                    "finalization"
                    if run.id in self._stopper.finalizing()
                    else "shutdown"
                    if shutdown_cancelled
                    else "nobody"
                )
                event = crashed_run_event(error, ending)
                if event is not None:
                    end_crashed_run(self.settings.database_path, run.id, event)
                    if isinstance(error, FinalWriteFailed):
                        self._schedules.count_unsaved_schedule(run, event)
        finally:
            # Whatever the store did above, the tab closes and the queues move.
            # The keep-awake count drops last, after the queues may have
            # started the next run, so the assertion does not churn between
            # back-to-back runs. This covers done, failed and cancelled.
            try:
                self._tabs.close(run.id)
                self._scheduled.ended(run.id)
                if not task.cancelled():
                    self.advances.advance(run.conversation_id)
                # A scheduled run cut off with no outward call claims its
                # one retry here, whatever ended it (provider error,
                # watchdog, crash); a shutdown cancel claims too, and the
                # pending claim fires after the restart.
                self._retry.run_ended(run.id, run.schedule_id)
            finally:
                self._keep_awake.run_ended()

    async def stop(self, run_id: str) -> StopOutcome:
        """Stop one in-flight run at the owner's request."""
        return await self._end(run_id, Error(code="interrupted", message=STOPPED_MESSAGE))

    async def _end(self, run_id: str, event: Error) -> StopOutcome:
        """End one in-flight run with ``event``, joining any stop in flight.

        The finalization is owned by the stopper, not by this caller, so
        cancelling the Stop request cannot abandon the run half-stopped;
        see ``run_stop`` for the joined-caller outcome. A scheduled run
        stopped while queued in its home chat has no task whose done
        callback frees its scheduled-concurrency slot, so free it here;
        a running one's slot frees in ``_task_done`` as before.
        """
        outcome = await self._stopper.end(run_id, event)
        if outcome == "stopped" and run_id not in self._run_tasks:
            run = RunStore(self.settings.database_path).get_run(run_id)
            if run is not None and run.schedule_id is not None:
                self._scheduled.ended(run_id)
        return outcome

    async def stop_all(self) -> list[str]:
        """Stop every in-flight run, oldest first (see ``StopAll.stop_all``)."""
        return await self.stops.stop_all()

    def _spawn(
        self,
        run: Run,
        plan: RunPlan,
        failure: StartFailure | None,
        owner_visible: bool,
        finalize: FinalizeRun,
        kind: RunKind,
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
                self._secret_broker,
                stop_sink=self._no_progress.sink(run.id, owner_visible),
            )
        )
        self._run_tasks[run.id] = task
        task.add_done_callback(partial(self._task_done, run))
        self._watchdogs.arm(run.id, kind)
        # The task body has not run yet, so the assertion is requested
        # before the run does any work.
        self._keep_awake.run_started()
        return task

    def _start(
        self,
        message: MessageRun,
        failure: StartFailure | None,
        plan: Callable[[list[ChatMessage]], RunPlan],
        owner_visible: bool,
        kind: RunKind,
    ) -> tuple[str, asyncio.Task[None]] | None:
        self.refuse_when_closing()
        run = enqueue(self.settings.database_path, message)
        if run is None:
            return None
        try:
            history = self._plans.history(
                run.conversation_id,
                ConversationStore(self.settings.database_path).list_messages(run.conversation_id),
            )
            return run.id, self._spawn(
                run, plan(history), failure, owner_visible, finish_existing_run, kind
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

    def consolidate(self, access: RunToolAccess, snapshot: str) -> asyncio.Task[None]:
        """Start the memory tidy run (see ``PrivateRuns.consolidate``); refused while closing."""
        self.refuse_when_closing()
        return self._private.consolidate(access, snapshot)

    def text_job(self, job: TextJob) -> str | None:
        """Track a tool-free private run (see ``PrivateRuns.text_job``); refused while closing."""
        self.refuse_when_closing()
        return self._private.text_job(job)

    def interactive(
        self,
        conversation_id: str,
        text: str,
        message_id: str | None,
        attachment_ids: tuple[str, ...] = (),
        *,
        skill: SkillInvocation | None = None,
        literal: bool = False,
        reply_to: ReplyTarget | None = None,
    ) -> str | None:
        self.refuse_when_closing()
        return self._chats.interactive(
            conversation_id, text, message_id, attachment_ids, skill, literal, reply_to
        )

    def revise(self, conversation_id: str, message_id: str, text: str | None) -> str | None:
        """Cut the chat back to one message and answer it (see ``ChatQueue.revise``)."""
        self.refuse_when_closing()
        return self._chats.revise(conversation_id, message_id, text)

    def refuse_when_closing(self) -> None:
        """Every run entry point starts nothing while closing or erasing; the
        memory tidy asks before it writes its backup, so a refusal leaves no copy."""
        if self._closing:
            raise EngineClosing
        self.erase_gate.refuse()

    def resume_queue(self) -> None:
        self._retry.startup()
        self._chats.resume_except(frozenset(), 1)

    def _after_resume(self) -> None:
        self._scheduled.drain()
        self._retry.poke()

    def resume_run(self, run_id: str) -> tuple[str, str | None]:
        """Resume a cut-off run at the owner's request (see ``ChatQueue.resume_run``)."""
        self.refuse_when_closing()
        return self._chats.resume_run(run_id)

    def scheduled(self, due: DueSlot) -> None:
        """Fire one due slot (see ``ScheduledRuns.offer``); none fires during an erase."""
        if not self.erase_gate.up:
            self._schedules.offer(due)

    def generate_feed(self) -> tuple[FeedOutcome, str | None]:
        """Start a feed Generate run (see ``FeedRuns.generate``); refused while closing."""
        self.refuse_when_closing()
        return self._feed.generate()

    def hook(self, schedule_id: str, payload: str) -> HookCall:
        """Queue an admitted hook call (see ``ScheduledRuns.hook``); refused while closing."""
        self.refuse_when_closing()
        return self._schedules.hook(schedule_id, payload)

    def begin_closing(self) -> None:
        """Refuse new work from now on (no message, tidy, text job, slot or
        advance retry); running work is untouched. A settings restart calls it
        before stopping the server, so nothing slips in before shutdown."""
        self._closing = True
        self.advances.close()

    async def close(self) -> None:
        """Refuse new work, then wind every run down (see ``run_shutdown``)."""
        self.begin_closing()
        # Free tool calls waiting out an owner hold (task 597): they are
        # HTTP request tasks, not run tasks, so cancelling runs alone
        # would leave them parked until their slice expires.
        if self._owner_control is not None:
            self._owner_control.close()
        self._retry.close()
        await wind_down(
            LauncherWork(
                self._stopper,
                self._run_tasks,
                self._watchdogs,
                self._shutdown_cancelled,
                self.stops.tasks,
                self._no_progress,
                self._schedules.push_tasks,
                self._tabs,
                self._keep_awake,
            )
        )
