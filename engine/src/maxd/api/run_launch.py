"""Launch chat, scheduled and private runs and manage their lifetimes."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable, ValuesView
from dataclasses import replace
from datetime import datetime
from functools import partial
from typing import Literal

from maxd.agent.history import HistoryTurn, build_history
from maxd.agent.local_time import system_zone
from maxd.agent.prompt import (
    TOOL_FREE_BASE_PROMPT,
    base_system_prompt,
    chat_working_prompt,
)
from maxd.agent.prompt_version import PROMPT_VERSION
from maxd.api.chat_advance import ChatAdvances
from maxd.api.chat_history import chat_history, current_chat_attachments
from maxd.api.go_run import GoTools, PublicGoPrompt
from maxd.api.run_crash import (
    CrashEnding,
    FinalWriteFailed,
    crashed_run_event,
    end_crashed_run,
)
from maxd.api.run_execute import (
    FinalizeRun,
    RunPlan,
    StartFailure,
    execute_run,
    finish_existing_run,
    keep_event,
    owner_prompt,
    record_schedule_outcome,
)
from maxd.api.run_execute import (
    RunToolAccess as RunToolAccess,
)
from maxd.api.run_limits import RUN_LIMITS as RUN_LIMITS
from maxd.api.run_limits import RunKind, RunLimits
from maxd.api.run_stop import RunStopper
from maxd.api.run_tabs import RunTabCloser, RunTabs
from maxd.api.run_watchdogs import RunWatchdogs, StopOutcome
from maxd.api.scheduled_launch import scheduled_claim
from maxd.api.scheduled_queue import HookCall, QueueItem, ScheduledQueue
from maxd.api.scheduled_retry import ScheduledRetry
from maxd.api.text_job import PrivateReply, TextJob
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import KeepAwake
from maxd.desktop.service import DesktopError
from maxd.engine_closing import EngineClosing as EngineClosing
from maxd.memory.consolidation import PROMPT, SYSTEM_PROMPT, TITLE, tidy_event, tidy_history
from maxd.model_choice import ModelChoice, resolve_choice
from maxd.providers.base import ChatMessage, Error, Provider, ProviderPrompt
from maxd.providers.user_input import skill_user_input
from maxd.run_error_detail import STOPPED_MESSAGE as STOPPED_MESSAGE
from maxd.schedules.due import DueSlot, slot_too_late
from maxd.schedules.hooks import HOOK_APPROVAL_MODE, hook_run_text
from maxd.schedules.models import ApprovalMode, ScheduleOut
from maxd.secret_requests.broker import SecretBroker
from maxd.settings import Settings
from maxd.store import ConversationStore, Message, Run, RunStore
from maxd.store.chat_queue import (
    SkillInvocation,
    admit_chat_message,
    claim_next_chat_message,
    current_chat_text,
    finish_chat_message,
    waiting_chats,
)
from maxd.store.goals import ScheduleStore
from maxd.store.history import read_history_summary, store_history_summary
from maxd.store.message_revise import revise_message
from maxd.store.run_queue import MessageRun, enqueue, record_skipped_schedule
from maxd.store.run_resume import (
    claim_manual_resume,
    load_cut_off,
    provider_supports_resume,
    resume_note_for,
)
from maxd.store.skills import Skill, SkillStore

logger = logging.getLogger(__name__)


class QueuedStartFailed(Exception):
    """A claim failed to spawn; its run is interrupted or that write is retrying."""


class StopAllIncomplete(Exception):
    """Stop-all stopped every run it could; these runs' stops failed."""

    def __init__(self, run_ids: tuple[str, ...]) -> None:
        super().__init__(f"{len(run_ids)} run(s) could not be stopped: {', '.join(run_ids)}")
        self.run_ids = run_ids


def _with_resume_note(plan: RunPlan, note: str) -> RunPlan:
    """The same plan, with the resume note appended to its system prompt."""
    prompt = plan.prompt

    def briefed() -> ProviderPrompt:
        built = prompt()
        return ProviderPrompt(built.history, built.system.rstrip() + "\n\n" + note + "\n")

    return replace(plan, prompt=briefed)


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
    ) -> None:
        self.settings = settings
        self.provider = provider
        self._now = now
        self._run_tasks: dict[str, asyncio.Task[None]] = {}
        self._desktop_ready = desktop_ready
        self._access = access
        self._go_tools = go_tools
        self._broker = broker
        self._secret_broker = secret_broker
        self._tabs = RunTabCloser(tabs)
        self._keep_awake = keep_awake
        self._shutdown_cancelled: set[asyncio.Task[None]] = set()
        # The advances no client retries go through here (see chat_advance).
        self.advances = ChatAdvances(
            self._advance, limits.advance_retry_seconds, self._end_failed_start
        )
        self._stopper = RunStopper(
            settings.database_path,
            self._run_tasks.get,
            self._shutdown_cancelled.__contains__,
            self._tabs.close,
            self.advances.advance,
            self._timed_out_schedule,
        )
        self._watchdogs = RunWatchdogs(limits, self._end)
        self._scheduled = ScheduledQueue(
            limits.scheduled_concurrency,
            self._launch_queued,
            self._paused,
            self._scheduler_held,
        )
        self._retry = ScheduledRetry(
            settings.database_path,
            settings.provider,
            limits.scheduled_retry_seconds,
            limits.scheduled_concurrency,
            self.advances.advance,
            self._paused,
            now,
        )
        self.skills_enabled = False  # Only an explicit test harness may opt in.
        self._closing = False
        self._stopping_all = 0
        #: Every Stop everything that has started, so background work
        #: that is not a run (the Mail reply sweep) can stop on one.
        self._stop_all_count = 0
        self._stop_alls: set[asyncio.Task[list[str]]] = set()
        # Waiting runs a stop everything snapshot could not end, by
        # conversation, in snapshot order (task 473, decision D): they
        # must never start afterwards, so the next advance of their
        # chat ends them instead of claiming them. In memory only:
        # no store column carries the mark across a restart.
        self._held_waiting: dict[str, list[str]] = {}
        self._blocked_logged: set[tuple[str, str]] = set()
        self._push_tasks: set[asyncio.Task[None]] = set()

    @property
    def tasks(self) -> ValuesView[asyncio.Task[None]]:
        """The runs still in flight, as a read-only view of the one task map."""
        return self._run_tasks.values()

    def _paused(self) -> bool:
        return self._closing or self._stopping_all > 0

    def stopping(self) -> bool:
        """Whether a Stop everything or shutdown is in progress."""
        return self._paused()

    def stop_all_count(self) -> int:
        """How many Stop everything requests have started since launch."""
        return self._stop_all_count

    def _scheduler_held(self) -> bool:
        """Whether the scheduler-wide hold is on, read fresh on every call.

        A read that fails counts as held, as in the scheduler: starting work
        the owner paused is worse than waiting for the next advance (review
        400, item 1).
        """
        try:
            return ScheduleStore(self.settings.database_path).scheduler_hold().paused
        except Exception:
            logger.exception("scheduler_hold_unavailable")
            return True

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
                        self._count_unsaved_schedule(run, event)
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

    def _count_unsaved_schedule(self, run: Run, event: Error) -> None:
        """Feed a scheduled run whose final write failed to its streak.

        The run ends ``transient``, a code the streak does not count
        (the network's state), but this failure is Max's own: the
        commit that would have counted it is the write that failed, so
        without this the schedule neither counts the failure nor
        pushes, and could fail every slot silently. Counting goes
        through record_schedule_outcome, which logs a store failure
        instead of raising: the store may be the thing that is
        failing, and that must not break the done callback's cleanup.
        The push mirrors _timed_out_schedule; notifier methods only
        queue a delivery, so the queued task never waits on the
        network.
        """
        if run.schedule_id is None:
            return
        schedule_failures = record_schedule_outcome(
            self.settings.database_path, run, event, False, final_write_failed=True
        )
        notify = self._broker.notify
        if notify is None:
            return
        push = asyncio.get_running_loop().create_task(
            self._push_unsaved_schedule(run, event, schedule_failures)
        )
        self._push_tasks.add(push)
        push.add_done_callback(self._push_tasks.discard)

    async def _push_unsaved_schedule(
        self, run: Run, event: Error, schedule_failures: int | None
    ) -> None:
        notify = self._broker.notify
        if notify is None:
            return
        try:
            await notify.run_ended(run, event, "", True, schedule_failures)
        except Exception as error:
            logger.warning("push_hook_failed", extra={"error": type(error).__name__}, exc_info=True)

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

    async def _timed_out_schedule(self, run: Run, event: Error) -> None:
        """Feed a scheduled run's timeout to its failure streak and push.

        The watchdog ends the run here, outside ``execute_run``, so
        without this a timed-out scheduled run would neither count
        toward the failure rule nor push. The cancelled run task
        cannot finalize, so nothing counts twice. An owner stop
        (``interrupted``) never reaches here.

        The push goes out at most once, and only when the timeout won,
        because only that finalization reaches here. Notifier methods
        only queue a delivery; they never wait on the network, so
        awaiting the push here delays neither a joined stop nor
        shutdown.
        """
        schedule_failures = await asyncio.to_thread(
            record_schedule_outcome, self.settings.database_path, run, event, False
        )
        notify = self._broker.notify
        if notify is None:
            return
        try:
            await notify.run_ended(run, event, "", True, schedule_failures)
        except Exception as error:
            logger.warning("push_hook_failed", extra={"error": type(error).__name__}, exc_info=True)

    async def stop_all(self) -> list[str]:
        """Stop every in-flight run and return the stopped ids, oldest first.

        This ends runs; it does not pause schedules, so a stopped schedule
        still fires at its next slot. A scheduled slot still waiting its
        turn starts none of that: it is recorded as skipped, which
        consumes it, so the resume below and the next tick offer it no
        more, while its schedule stays on for later slots. A stop that
        fails does not end the loop: every other run is still stopped,
        including the waiting messages of a chat whose running run could
        not be stopped, the chats of the failed runs are not advanced
        (their queued messages belong to the stop), nor retried by an
        advance that was already waiting to retry, and one
        ``StopAllIncomplete`` names the failed runs at the end. A waiting
        message whose own end write failed too is remembered as held: it
        never starts afterwards, and the next advance of its chat (the
        owner's next message, a hand stop, the end retry) ends it instead
        of claiming it. A later stop of a failed run retries it and
        advances its chat.

        If reading the snapshot itself fails, nothing is stopped and
        this call resumes no chat and drains no scheduled slot: with
        no snapshot there is no held set to resume around, so resuming
        would start the very queued messages the owner asked to stop.
        Waiting scheduled slots are still recorded as skipped: that
        starts nothing and is what the owner asked for. The pause still
        lifts, so the launcher is not wedged; the waiting messages stay
        waiting until the next advance (the owner's next message, a run
        ending) or the owner presses Stop everything again, and the read
        error reaches the caller.

        The loop is owned here, not by the request, and the caller awaits
        it through a shield, as a single stop's finalization is. The
        request is cancelled in one case, a shutdown: uvicorn cancels
        the requests still running after its two-second grace, then the
        lifespan closes this launcher. A client that disconnects or
        times out cancels nothing; the handler runs to its end and only
        the answer is lost. Cancelled inside the request, the loop left
        the rest of its snapshot running, its resume could start a
        waiting message of a chat it had not reached, and the messages
        still waiting started after the restart, against the owner's
        Stop everything. The clients do not retry this request (the Mac
        menu bar shows the error and refreshes its list; the iPhone's
        Stop everything card shows the failed count), so the remaining
        stops finish here and ``close`` waits for them. Cancelling abandons only the
        answer: a stop that fails afterwards is logged and nobody gets
        its error, and messages accepted after the snapshot start once
        the stops have finished, as after an uncancelled stop everything.
        """
        task = asyncio.create_task(self._stop_all_snapshot())
        self._stop_alls.add(task)
        task.add_done_callback(self._stop_all_done)
        return await asyncio.shield(task)

    def _stop_all_done(self, task: asyncio.Task[list[str]]) -> None:
        self._stop_alls.discard(task)
        if (
            not task.cancelled()
            and (error := task.exception()) is not None
            and not isinstance(error, StopAllIncomplete)
        ):
            # A caller that was still waiting saw this failure; one that
            # had already disconnected did not, so leave a record. The
            # failed runs of a StopAllIncomplete are already logged one
            # by one in the loop.
            logger.error("stop_all_failed", exc_info=error)

    async def _stop_all_snapshot(self) -> list[str]:
        stopped: list[str] = []
        failed: list[tuple[Run, Exception]] = []
        snapshot_read = False
        self._stopping_all += 1
        self._stop_all_count += 1
        try:
            snapshot = RunStore(self.settings.database_path).list_in_flight()
            snapshot_read = True
            for run in snapshot:
                try:
                    outcome = await self.stop(run.id)
                except Exception as error:
                    logger.error("run_stop_all_failed", extra={"run_id": run.id}, exc_info=error)
                    failed.append((run, error))
                    if run.status == "queued":
                        held = self._held_waiting.setdefault(run.conversation_id, [])
                        if run.id not in held:
                            held.append(run.id)
                    continue
                self._forget_held(run)
                if outcome == "stopped":
                    stopped.append(run.id)
        finally:
            try:
                # Still paused, so no waiting slot can start between
                # taking them and recording each one as skipped; slots
                # offered while the stops ran are waiting too by now.
                self._skip_waiting_scheduled()
            finally:
                self._stopping_all -= 1
            # Only a snapshot that was read may resume the queue: a
            # failed read has no held set, and resuming around an
            # empty one would start the queued messages this stop
            # everything was asked to stop (task 587).
            if snapshot_read:
                held = frozenset(run.conversation_id for run, _ in failed)
                for conversation_id in held:
                    self.advances.cancel(conversation_id)
                self._resume_queue_except(held, 1)
        if failed:
            raise StopAllIncomplete(tuple(run.id for run, _ in failed)) from failed[0][1]
        return stopped

    def _skip_waiting_scheduled(self) -> None:
        """Record every waiting scheduled slot as skipped by the owner.

        Each record consumes its slot, so neither the resume after
        stop everything nor the next scheduler tick offers it again.
        One slot failing to record is logged and does not strand the
        others or the resume.
        """
        for due in self._scheduled.take_waiting():
            try:
                recorded = record_skipped_schedule(
                    self.settings.database_path, due, "interrupted", STOPPED_MESSAGE
                )
                if not recorded:
                    recorded = self._record_skip_fresh(due)
            except Exception:
                logger.exception("schedule_skip_failed", extra={"schedule_id": due.schedule.id})
                continue
            logger.info(
                "schedule_skipped_stop_all",
                extra={"schedule_id": due.schedule.id, "recorded": recorded},
            )

    def _record_skip_fresh(self, due: DueSlot) -> bool:
        """Record the skip against the schedule as it stands now.

        The waiting snapshot went stale while the slot waited, most
        often an edit; stop everything still skips that slot, so retry
        once with the fresh row. A schedule since disabled or deleted,
        a one-off rescheduled to another time, and a slot already
        spent need no record: none of them is offered again as it was.
        """
        fresh = ScheduleStore(self.settings.database_path).get(due.schedule.id)
        if fresh is None or not fresh.enabled:
            return False
        if fresh.kind == "once":
            if fresh.run_at != due.at or fresh.last_slot == due.at:
                return False
        elif fresh.last_slot is not None and due.at <= fresh.last_slot:
            return False
        return record_skipped_schedule(
            self.settings.database_path, DueSlot(fresh, due.at), "interrupted", STOPPED_MESSAGE
        )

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
            history = self._history(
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

    def _chat_plan(
        self,
        zone: Callable[[], str],
        history: list[ChatMessage],
        chat_mode: ApprovalMode | None,
        scheduled: bool,
        choice: ModelChoice,
        frame: Literal["chat", "scheduled", "hook"] | None = None,
    ) -> RunPlan:
        """A chat or scheduled run; without tool access it gets the tool-free prompt."""
        base = (
            TOOL_FREE_BASE_PROMPT
            if self._access is None
            else base_system_prompt(self.settings.provider)
        )
        prompt = partial(
            owner_prompt,
            self.settings.data_dir,
            chat_working_prompt(base, chat_mode),
            self._now,
            zone,
            history,
            frame or ("scheduled" if scheduled else "chat"),
        )
        return RunPlan(
            prompt,
            self._access,
            keep_event,
            choice,
            prompt_version=PROMPT_VERSION,
            keep_tool_digest=True,
        )

    def _history(self, conversation_id: str, messages: list[Message]) -> list[ChatMessage]:
        """The history a run receives: stored turns with their tool digests,
        older turns folded into the conversation's stored summary once the
        budget passes (task 338). A fold is stored before the run starts,
        so the next run reuses it instead of folding the same turns again.
        """
        path = self.settings.database_path
        turns = [
            HistoryTurn(message.id, message.role, message.text, message.tool_digest)
            for message in messages
        ]
        summary, through = read_history_summary(path, conversation_id)
        window = build_history(turns, summary, through)
        if window.folded:
            store_history_summary(path, conversation_id, window.summary, window.summary_through)
        return window.messages

    def _choice(self, schedule: ScheduleOut | None) -> ModelChoice:
        """A scheduled run may pin its own model and effort; a chat follows the settings."""
        if schedule is None:
            return self.settings.claude_choice
        return resolve_choice(self.settings.claude_choice, schedule.model, schedule.effort)

    def consolidate(self, access: RunToolAccess, snapshot: str) -> asyncio.Task[None]:
        """Start the memory tidy run in the tidy conversation, on its own tool endpoint.

        The conversation is the one engine conversation every tidy pass
        reuses, out of the chat list; the run's prompt is built from the
        snapshot alone, so earlier passes never become instructions, and
        it records no memory text in its events or reply.
        Raises ``EngineClosing`` once shutdown has begun, before anything is written.
        """
        self.refuse_when_closing()
        conversation = ConversationStore(self.settings.database_path).engine_conversation(
            TITLE, "memory_tidy"
        )
        message = MessageRun(conversation.id, PROMPT, self.settings.provider, "full_auto", None)
        started = self._start(
            message,
            None,
            lambda _history: RunPlan(
                partial(ProviderPrompt, tidy_history(snapshot), SYSTEM_PROMPT),
                access,
                tidy_event,
                self.settings.claude_choice,
            ),
            False,
            "tidy",
        )
        if started is None:
            raise RuntimeError("The memory consolidation conversation is unavailable")
        return started[1]

    def text_job(self, job: TextJob) -> str | None:
        """Track a tool-free run with private input and validated output.

        Raises ``EngineClosing`` once shutdown has begun, before anything is written.
        """
        self.refuse_when_closing()
        if self.provider is None or self.settings.provider == "opencode-go":
            return None
        chat = ConversationStore(self.settings.database_path).engine_conversation(
            job.title, job.title_kind
        )
        message = MessageRun(chat.id, job.title, self.settings.provider, "ask_risky", None)
        reply = PrivateReply(job)
        started = self._start(
            message,
            None,
            lambda _history: RunPlan(
                job.prompt, None, reply.keep, self.settings.claude_choice, reply.finish
            ),
            False,
            "text_job",
        )
        return started[0] if started is not None else None

    def interactive(
        self,
        conversation_id: str,
        text: str,
        message_id: str | None,
        attachment_ids: tuple[str, ...] = (),
        *,
        skill: SkillInvocation | None = None,
        literal: bool = False,
    ) -> str | None:
        self.refuse_when_closing()
        admission = admit_chat_message(
            self.settings.database_path,
            conversation_id,
            text,
            self.settings.provider,
            message_id,
            attachment_ids,
            skill=skill,
        )
        if admission is None:
            return None
        if admission.created or (skill is None and not literal):
            # The owner's message, sent after stop everything has
            # finished, un-holds the chat it held back, even while its
            # failed start's end write is still retrying: that retry
            # then advances the chat, ending any waiting message stop
            # everything held before the owner's new message runs.
            # Only an owner message releases.
            self.advances.release(conversation_id)
            self._dispatch(conversation_id)
        return admission.run_id

    def revise(self, conversation_id: str, message_id: str, text: str | None) -> str | None:
        """Cut the chat back to one message and start the run that answers it.

        ``text`` edits the owner's message; ``None`` asks the same turn again.
        The cut and the new run commit together in ``revise_message``, then the
        queue claims the run like any other accepted message. Raises
        ``ChatBusy``, ``MessageNotFound`` or ``NotRevisable`` untouched, so
        the route can answer with its own words.
        """
        self.refuse_when_closing()
        run_id = revise_message(
            self.settings.database_path,
            self.settings.attachments_dir,
            conversation_id,
            message_id,
            text,
            self.settings.provider,
        )
        if run_id is not None:
            self.advances.release(conversation_id)
            self._dispatch(conversation_id)
        return run_id

    def _dispatch(self, conversation_id: str) -> None:
        """Advance a chat for an owner message that is already durable.

        A transient store error (ending a held waiting message, or
        the claim itself) must not answer the owner's committed
        message with a failure or strand it: the advance retry tries
        again on the bounded schedule, and the held waiting messages
        stay waiting until their end write lands.
        """
        try:
            self._advance(conversation_id)
        except (sqlite3.OperationalError, OSError) as error:
            self.advances.advance_failed(conversation_id, error)

    def refuse_when_closing(self) -> None:
        """Every run entry point starts nothing once closing has begun.

        The memory tidy asks before it writes its backup, so a refused
        tidy leaves no copy behind.
        """
        if self._closing:
            raise EngineClosing

    def _forget_held(self, run: Run) -> None:
        held = self._held_waiting.get(run.conversation_id)
        if held is not None and run.id in held:
            held.remove(run.id)
            if not held:
                del self._held_waiting[run.conversation_id]

    def _end_held_waiting(self, conversation_id: str) -> None:
        """End the waiting messages stop everything held in this chat.

        Each ends with the same ``interrupted`` event a successful
        stop everything wrote, and only a landed end write (or a row
        another stop already ended) drops it from the held set: a
        store error leaves it waiting, propagates to the advance
        retry, and no claim passes it meanwhile, because the claim
        would take the oldest waiting message first. A held
        scheduled run frees its concurrency place once ended. Only a
        ``queued`` row ends here: one that has started since it was
        held stays held and ends through its stop path, never behind
        RunStopper's back, and its scheduled place stays taken.
        """
        held = self._held_waiting.get(conversation_id)
        if not held:
            return
        ended: list[str] = []
        store = RunStore(self.settings.database_path)
        try:
            for run_id in list(held):
                if store.try_end_queued_run(
                    run_id, Error(code="interrupted", message=STOPPED_MESSAGE)
                ):
                    held.remove(run_id)
                    ended.append(run_id)
                    continue
                run = store.get_run(run_id)
                if run is None or run.status not in ("queued", "running"):
                    # Another stop already ended it; drop it and free
                    # any place that stop left behind.
                    held.remove(run_id)
                    ended.append(run_id)
        finally:
            if not held:
                self._held_waiting.pop(conversation_id, None)
            for run_id in ended:
                self._scheduled.ended(run_id)

    def _advance(self, conversation_id: str) -> None:
        if self._paused():
            return
        # Before any claim, on every path that advances a chat (the
        # owner's message, a hand stop, the end retry, a run ending,
        # a resume): a waiting message stop everything could not end
        # is ended here, never claimed.
        self._end_held_waiting(conversation_id)
        path = self.settings.database_path
        # A scheduled row waiting in its home chat stays queued while the
        # hold is on; releasing it resumes the chat (the hold route calls
        # ``resume_queue``), so the row is held, never lost (review 400).
        held = self._scheduler_held()
        while (
            run := claim_next_chat_message(path, conversation_id, include_scheduled=not held)
        ) is not None:
            try:
                self._start_claimed(run)
            except QueuedStartFailed as error:
                # The POST may already be durable. Report the incident in logs
                # and the run's terminal event, not as a failed admission.
                logger.error(
                    "chat_run_start_failed",
                    extra={"run_id": run.id, "error_type": type(error.__cause__).__name__},
                )
                # While the end write is still retrying, do not claim
                # again: the row is still ``running``, and a claim
                # against the store that just refused the end write can
                # block on its busy timeout and then raise, answering
                # the owner's durable POST with a failure. The retry
                # that ends the row advances the chat, unless stop
                # everything has held it back since.
                if self.advances.end_retrying(run.id):
                    return
                continue
            return

    def _start_claimed(self, run: Run) -> None:
        try:
            self._start_queued_chat(run)
        except Exception as error:
            self.advances.end_failed_start(run.id, run.conversation_id)
            raise QueuedStartFailed from error

    def _end_failed_start(self, run_id: str) -> None:
        store = RunStore(self.settings.database_path)
        run = store.get_run(run_id)
        message = (
            "maxd could not start this run"
            if run is not None and run.schedule_id is not None
            else "maxd could not start this reply"
        )
        _ = store.try_interrupt_run(run_id, message)
        # The termination has committed (or a stop committed it first):
        # free the scheduled-concurrency place the run reserved when
        # its row was stored, so later schedules are not stranded
        # behind a start that already failed. This runs on the
        # end-write retry too, and only once the write lands: a store
        # error above propagates before the place is freed. An owner
        # run holds no place, so ``ended`` is a no-op for it.
        self._scheduled.ended(run_id)

    def _start_queued_chat(self, run: Run) -> None:
        if run.schedule_id is not None:
            self._start_claimed_schedule(run)
            return
        history = chat_history(
            self.settings.database_path,
            self.settings.attachments_dir,
            run.conversation_id,
            run.id,
        )
        failure = (
            None
            if run.provider == self.settings.provider
            else StartFailure(
                f"Chat requires {run.provider}; Max is configured for {self.settings.provider}.",
                False,
            )
        )
        skill = SkillStore(self.settings.database_path).invocation_skill(run.id)
        if skill is not None and self.settings.provider != "opencode-go":
            history, skill_failure = self._skill_history(skill, history)
            failure = skill_failure or failure
        if self.settings.provider == "opencode-go":
            # Go gets only the current message, never the history built
            # above (steered corrections included): a follow-up restates
            # what it needs (task 374).
            current = current_chat_text(self.settings.database_path, run)
            if skill is not None:
                failure = StartFailure("Skill is not available on this provider.", False)
            elif current is None:
                failure = StartFailure("No current Go chat message was found.", False)
            prompt = PublicGoPrompt(
                current or "",
                with_tools=self._go_tools is not None,
                attachments=current_chat_attachments(
                    self.settings.database_path,
                    self.settings.attachments_dir,
                    run.conversation_id,
                    run.id,
                ),
            )
            plan = RunPlan(prompt, self._go_tools, keep_event, self.settings.claude_choice)
        else:
            note = resume_note_for(self.settings.database_path, run.id)
            if note is not None and (not history or history[-1].role != "user"):
                # A resume stores no owner message; the provider still needs
                # the history to end with a user turn.
                history.append(ChatMessage("user", "Continue the interrupted task."))
            plan = self._chat_plan(
                system_zone, history, run.approval_mode, False, self.settings.claude_choice
            )
            if note is not None:
                plan = _with_resume_note(plan, note)
        if skill is not None and isinstance(plan.access, RunToolAccess):
            # Provider-native search is not an engine-mediated action.
            plan = replace(
                plan,
                access=replace(plan.access, web_search=False, private_diagnostics=True),
                keep_tool_digest=False,
            )
        self._spawn(run, plan, failure, True, finish_chat_message, "chat")

    def _skill_history(
        self, skill: Skill, history: list[ChatMessage]
    ) -> tuple[list[ChatMessage], StartFailure | None]:
        if not self.skills_enabled or skill.instructions is None:
            return history, StartFailure("Skill is not available on this engine.", False)
        visible = history[-1].text
        prefix = "/" + skill.slug
        if visible != prefix and not visible.startswith(prefix + " "):
            raise ValueError("Skill invocation text does not match the stored revision.")
        words = visible[len(prefix) + 1 :]
        history[-1] = replace(history[-1], text=skill_user_input(skill.instructions, words))
        return history, None

    def _start_claimed_schedule(self, run: Run) -> None:
        """Spawn a scheduled run claimed from its home chat's queue.

        The plan, timezone and desktop/provider start failure are
        decided at claim time (``scheduled_launch``); the finalize,
        failure streak and push are the scheduled ones, exactly as
        when the slot spawned directly. The run holds its
        scheduled-concurrency slot from when its row was stored
        until it ends, queue wait included.
        """
        claim = scheduled_claim(
            self.settings.database_path,
            run,
            self.settings.provider,
            self._desktop_ready,
            self._chat_plan,
            self._choice,
        )
        plan = claim.plan
        if self.settings.provider == "opencode-go":
            # Go gets only the snapshotted schedule prompt and no tools
            # (task 374); the claim's desktop/provider failure stands. A
            # resume run stores no prompt of its own: it never runs empty.
            current = current_chat_text(self.settings.database_path, run)
            if current is None and claim.failure is None:
                claim = replace(
                    claim, failure=StartFailure("No current Go schedule prompt was found.", False)
                )
            plan = RunPlan(
                PublicGoPrompt(
                    current or "",
                    with_tools=False,
                    attachments=current_chat_attachments(
                        self.settings.database_path,
                        self.settings.attachments_dir,
                        run.conversation_id,
                        run.id,
                    ),
                ),
                None,
                keep_event,
                claim.plan.choice,
            )
        self._scheduled.track(run.id, schedule_id=run.schedule_id)
        plan = replace(plan, due=self._scheduled.take_due(run.id))
        self._spawn(run, plan, claim.failure, True, finish_existing_run, "scheduled")

    def resume_queue(self) -> None:
        self._retry.startup()
        self._resume_queue_except(frozenset(), 1)

    def resume_run(self, run_id: str) -> tuple[str, str | None]:
        """Resume a cut-off run at the owner's request (task 333).

        Returns ``(outcome, new_run_id)``: ``created``, ``unknown``,
        ``not_resumable``, ``provider_mismatch`` or ``provider_unsupported``
        (neither of the last two consumes the once-only resume). Raises
        ``EngineClosing`` while closing.
        """
        self.refuse_when_closing()
        cut_off = load_cut_off(self.settings.database_path, run_id)
        if cut_off is None:
            return "unknown", None
        if not provider_supports_resume(self.settings.provider):
            # Refused before the claim, so switching back keeps the resume.
            return "provider_unsupported", None
        if not cut_off.eligible:
            return "not_resumable", None
        if cut_off.run.provider not in (None, self.settings.provider):
            return "provider_mismatch", None
        new_run_id = claim_manual_resume(
            self.settings.database_path, run_id, cut_off.note, self.settings.provider
        )
        if new_run_id is None:
            return "not_resumable", None
        # The owner's resume un-holds the chat, as an owner message does.
        self.advances.release(cut_off.run.conversation_id)
        self._advance(cut_off.run.conversation_id)
        return "created", new_run_id

    def _resume_queue_except(self, held: frozenset[str], attempt: int) -> None:
        """Advance every waiting chat not in ``held``, then drain the scheduled queue.

        A store error listing the waiting chats retries the chat part on
        the bounded advance schedule; the scheduled drain runs whatever
        the chat part did, so a waiting slot is never stranded by it.
        """
        if self._paused():
            return
        try:
            chats = waiting_chats(self.settings.database_path)
        except (sqlite3.OperationalError, OSError) as error:
            self.advances.resume_failed(held, self._resume_queue_except, attempt, error)
        else:
            self.advances.resume_succeeded()
            for chat in chats:
                if chat not in held:
                    self.advances.advance(chat)
        finally:
            self._scheduled.drain()
            self._retry.poke()

    def scheduled(self, due: DueSlot) -> None:
        """Fire one due slot, unless its provider is not the configured one.

        A blocked schedule is skipped: no run is created and its slot is
        not consumed, so when the provider matches again the skipped slot
        runs at the next tick and a one-off schedule runs late rather than
        never. The reason reaches the owner as the schedule's
        ``blocked``; here it is logged once per schedule and
        provider per process, not once per tick. A slot over the
        scheduled concurrency limit, or due while its schedule's
        previous run is still in flight, waits its turn in
        ``ScheduledQueue``: one run per schedule at a time.
        """
        if not self._blocked(due.schedule):
            self._scheduled.offer(due)

    def _blocked(self, schedule: ScheduleOut) -> bool:
        if schedule.provider == self.settings.provider:
            return False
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
        return True

    def _launch_scheduled(self, due: DueSlot) -> str | None:
        schedule = due.schedule
        if self._scheduler_held():
            # The hold was set after this slot left the queue: start nothing.
            # No row is stored, so the slot is not consumed and the next
            # tick after the hold lifts fires it (review 400, item 1).
            logger.info("schedule_held", extra={"schedule_id": schedule.id})
            return None
        if slot_too_late(schedule.kind, due.at, self._now()):
            # A cron slot this late is dropped (due_slots already
            # filters it; a slot that waited in the queue past the
            # limit lands here). A one-off records its skip, so the
            # Activity feed shows it, instead of launching.
            if schedule.kind == "once":
                recorded = record_skipped_schedule(self.settings.database_path, due)
                logger.info(
                    "schedule_skipped_too_late",
                    extra={"schedule_id": schedule.id, "recorded": recorded},
                )
            return None
        message = MessageRun(None, schedule.prompt, schedule.provider, schedule.approval_mode, due)
        # Store the queued row in the home chat, then advance that
        # chat: the run claims at once when the chat is idle and
        # waits behind an owner run otherwise. A store failure here
        # leaves the slot unconsumed (the claim transaction rolled
        # back), so the next tick retries; a failure after the claim
        # goes through the chat queue's failed-start ending. The
        # claim reads the schedule as it stands then (timezone,
        # desktop need, model and effort) in scheduled_claim.
        run = enqueue(self.settings.database_path, message)
        if run is None:
            # Edited or deleted between the scheduler's snapshot and the
            # claim; the slot is not consumed and the next tick retries.
            logger.info("schedule_claim_skipped", extra={"schedule_id": schedule.id})
            return None
        # Reserve the concurrency place once, now the row is durable
        # and before advancing the chat: the advance may claim the run
        # and fail its start, ending it and freeing the place, all
        # before this returns, so registering the returned id in the
        # queue would leak that place until restart.
        self._scheduled.track(run.id, due)
        self.advances.advance(run.conversation_id)
        return run.id

    def hook(self, schedule_id: str, payload: str) -> HookCall:
        """Start a schedule now for an admitted signed hook call.

        The call shares the scheduled concurrency queue with due
        slots, so it waits behind them instead of jumping the cap,
        and waits out the scheduler hold with them. It claims no
        slot: the schedule's own timing is untouched. Raises
        ``EngineClosing`` once shutdown has begun, before anything
        is queued.
        """
        self.refuse_when_closing()
        call = HookCall(schedule_id, payload)
        self._scheduled.offer(call)
        return call

    def _launch_queued(self, item: QueueItem) -> str | None:
        if isinstance(item, HookCall):
            return self._launch_hook(item)
        return self._launch_scheduled(item)

    def _launch_hook(self, call: HookCall) -> str | None:
        """Launch one hook call from the schedule as it stands now.

        The route already checked the schedule when the call was
        admitted; a call that waited is checked again here, so one
        queued while the owner paused, deleted or re-pinned the
        schedule is dropped and logged instead of starting. The
        stored turn is the schedule's current prompt plus the fenced
        payload, in a fresh chat of its own (never the home chat:
        the payload is untrusted) at Ask Risky whatever the
        schedule's mode, and the provider prompt carries
        the hook frame. The concurrency place is reserved once the
        run row is stored, in the same synchronous step, so an
        instantly-ending run cannot leak it.
        """
        schedule = ScheduleStore(self.settings.database_path).get(call.schedule_id)
        if schedule is None or not schedule.enabled or self._blocked(schedule):
            call.outcome = "dropped"
            logger.info("hook_dropped", extra={"schedule_id": call.schedule_id})
            return None
        text = hook_run_text(schedule.prompt, call.payload)
        # Never the schedule's mode: see HOOK_APPROVAL_MODE.
        message = MessageRun(None, text, schedule.provider, HOOK_APPROVAL_MODE, None, schedule)
        failure = self._desktop_failure(schedule)
        plan: Callable[[list[ChatMessage]], RunPlan]
        if self.settings.provider == "opencode-go":
            # Go gets only the hook turn and no tools, as a claimed
            # scheduled run does (task 374).
            go_plan = RunPlan(
                PublicGoPrompt(text, with_tools=False, attachments=()),
                None,
                keep_event,
                self._choice(schedule),
            )
            plan = lambda _history: go_plan  # noqa: E731
        else:
            plan = partial(
                self._chat_plan,
                partial(str, schedule.timezone),
                chat_mode=None,
                scheduled=False,
                choice=self._choice(schedule),
                frame="hook",
            )
        started = self._start(message, failure, plan, True, "scheduled")
        if started is None:
            call.outcome = "dropped"
            logger.info("hook_dropped", extra={"schedule_id": call.schedule_id})
            return None
        self._scheduled.track(started[0], schedule_id=call.schedule_id)
        call.outcome = "started"
        call.run_id = started[0]
        run = RunStore(self.settings.database_path).get_run(started[0])
        call.conversation_id = run.conversation_id if run is not None else None
        return started[0]

    def _desktop_failure(self, schedule: ScheduleOut) -> StartFailure | None:
        if schedule.needs_desktop:
            try:
                self._desktop_ready()
            except DesktopError as error:
                return StartFailure(str(error), True)
        return None

    def begin_closing(self) -> None:
        """Refuse new work from now on; running work is untouched.

        No message, memory tidy, text job or scheduled slot starts after
        this, and no queue advance is retried. A settings restart calls it
        before stopping the server, so nothing can slip in between the
        restart decision and shutdown.
        """
        self._closing = True
        self.advances.close()

    async def close(self) -> None:
        self.begin_closing()
        self._retry.close()
        # A run being finalized is already cancelled once by its
        # finalization; cancelling it again could cut its cleanup short.
        # Wait for the finalization instead, so shutdown returns only
        # after the terminal state is durable. Cancelling a firing
        # watchdog abandons only the watchdog: its finalization is
        # shielded and gathered here directly. A stop that arrives after
        # this list was taken starts a finalization of its own, so keep
        # gathering until none is active; its queue advance is paused
        # while closing, so nothing new starts. Every run task cancelled
        # here is recorded first, so that stop knows shutdown already
        # cancelled it and does not cancel it a second time. A finalization
        # can end without ending its run task (the run had already
        # finished, or the finalization failed), so the next pass takes
        # that task: shutdown never returns with a run task still running.
        # A stop everything still running is gathered too, so its
        # remaining stops finish before shutdown returns; its resume is
        # paused while closing, so it starts nothing.
        while True:
            finalizing = self._stopper.finalizing()
            run_tasks = tuple(
                task for run_id, task in self._run_tasks.items() if run_id not in finalizing
            )
            watchdogs = self._watchdogs.active()
            for task in run_tasks:
                self._shutdown_cancelled.add(task)
                task.cancel()
            for task in watchdogs:
                task.cancel()
            await asyncio.gather(
                *run_tasks,
                *watchdogs,
                *self._stopper.active(),
                *self._stop_alls,
                return_exceptions=True,
            )
            if not self._stopper.active() and not self._run_tasks and not self._stop_alls:
                break
        # A crashed run's push is a queued delivery, not durable state, and
        # the notifier method returns before the network is touched, so
        # shutdown drains it instead of leaving a task pending.
        if self._push_tasks:
            await asyncio.gather(*self._push_tasks, return_exceptions=True)
        await self._tabs.drain()
        # Done callbacks may not have run yet; release the assertion here
        # so engine shutdown never leaves it held. Their later run_ended
        # calls are ignored once keep-awake is closed.
        await asyncio.to_thread(self._keep_awake.close)
