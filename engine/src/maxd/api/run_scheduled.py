"""Launch scheduled slots and hook calls, and account for their endings.

Split out of ``run_launch`` (tasks 328 and 369) so that file stays under
the size rule; ``RunLauncher`` delegates its scheduled entry points here.
The finalize a claimed scheduled run spawns with arrives as a callback
that looks ``finish_existing_run`` up on ``run_launch`` at call time,
where tests patch it.
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from functools import partial
from pathlib import Path

from maxd.agent.resume_note import CUT_OFF_CODES
from maxd.api.chat_advance import ChatAdvances
from maxd.api.chat_history import current_chat_attachments
from maxd.api.go_run import PublicGoPrompt
from maxd.api.run_chat_queue import Spawn
from maxd.api.run_execute import (
    FinalizeRun,
    RunPlan,
    StartFailure,
    keep_event,
    record_schedule_outcome,
)
from maxd.api.run_limits import RunKind
from maxd.api.run_plans import RunPlans
from maxd.api.scheduled_launch import scheduled_claim
from maxd.api.scheduled_queue import HookCall, QueueItem, RunNowCall, ScheduledQueue
from maxd.api.scheduled_retry import ScheduledRetry
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.service import DesktopError
from maxd.providers.base import ChatMessage, Error
from maxd.schedules.due import DueSlot, slot_too_late
from maxd.schedules.hooks import HOOK_APPROVAL_MODE, hook_run_text
from maxd.schedules.models import ScheduleOut
from maxd.settings import Settings
from maxd.store import Run, RunStore
from maxd.store.chat_queue import current_chat_text
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue, record_skipped_schedule
from maxd.store.scheduled_resumes import QueuedManualResume

# The launcher's own logger: the split moved this code, not the name its
# records carry, and tests listen for its records under ``run_launch``.
logger = logging.getLogger("maxd.api.run_launch")


#: Stores and spawns a run: ``RunLauncher._start``.
type StartRun = Callable[
    [MessageRun, StartFailure | None, Callable[[list[ChatMessage]], RunPlan], bool, RunKind],
    tuple[str, asyncio.Task[None]] | None,
]


def scheduler_held(database_path: Path) -> bool:
    """Whether the scheduler-wide hold is on, read fresh on every call.

    A read that fails counts as held, as in the scheduler: starting work
    the owner paused is worse than waiting for the next advance (review
    400, item 1).
    """
    try:
        return ScheduleStore(database_path).scheduler_hold().paused
    except Exception:
        logger.exception("scheduler_hold_unavailable")
        return True


class ScheduledRuns:
    """Scheduled slots and hook calls, from the queue to a stored run."""

    def __init__(
        self,
        settings: Settings,
        now: Callable[[], datetime],
        desktop_ready: Callable[[], None],
        broker: ApprovalBroker,
        queue: ScheduledQueue,
        retry: ScheduledRetry,
        advances: ChatAdvances,
        scheduler_held: Callable[[], bool],
        plans: RunPlans,
        start: StartRun,
        spawn: Spawn,
        finalize: Callable[[], FinalizeRun],
    ) -> None:
        self._settings = settings
        self._now = now
        self._desktop_ready = desktop_ready
        self._broker = broker
        self._queue = queue
        self._retry = retry
        self._advances = advances
        self._scheduler_held = scheduler_held
        self._plans = plans
        self._start = start
        self._spawn = spawn
        self._finalize = finalize
        self._blocked_logged: set[tuple[str, str]] = set()
        self.push_tasks: set[asyncio.Task[None]] = set()

    @property
    def _path(self) -> Path:
        return self._settings.database_path

    def count_unsaved_schedule(self, run: Run, event: Error) -> None:
        """Feed a scheduled run whose final write failed to its streak.

        The run ends ``transient``, a code the streak does not count
        (the network's state), but this failure is Max's own: the
        commit that would have counted it is the write that failed, so
        without this the schedule neither counts the failure nor
        pushes, and could fail every slot silently. Counting goes
        through record_schedule_outcome, which logs a store failure
        instead of raising: the store may be the thing that is
        failing, and that must not break the done callback's cleanup.
        The push mirrors watchdog_ended_schedule; notifier methods only
        queue a delivery, so the queued task never waits on the
        network.
        """
        if run.schedule_id is None:
            return
        schedule_failures = record_schedule_outcome(
            self._path, run, event, False, final_write_failed=True
        )
        notify = self._broker.notify
        if notify is None:
            return
        push = asyncio.get_running_loop().create_task(
            self._push_unsaved_schedule(run, event, schedule_failures)
        )
        self.push_tasks.add(push)
        push.add_done_callback(self.push_tasks.discard)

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

    async def watchdog_ended_schedule(self, run: Run, event: Error) -> None:
        """Account for a watchdog ending and check the shared retry eligibility.

        A timeout (``timed_out``) and a progress stop (``no_progress``,
        task 370) both end the run here, outside ``execute_run``; without
        this the run would neither count toward the failure rule nor push.
        An owner hold past its ceiling (``owner_hold_expired``, task 597)
        comes through here too: it never counts as a failure, but the owner
        still gets the push. The cancelled task cannot finalize, so nothing
        counts twice, and an owner stop (``interrupted``) never reaches
        here. The push goes out at most once, and only when the watchdog won,
        because only that finalization reaches here. Notifier methods
        only queue a delivery; they never wait on the network, so
        awaiting the push here delays neither a joined stop nor
        shutdown.
        """
        schedule_failures = await asyncio.to_thread(
            record_schedule_outcome, self._path, run, event, False
        )
        if event.code in CUT_OFF_CODES:
            # The done callback preceded the durable watchdog ending.
            await self._retry.watchdog_ended(run.id)
        notify = self._broker.notify
        if notify is None:
            return
        try:
            await notify.run_ended(run, event, "", True, schedule_failures)
        except Exception as error:
            logger.warning("push_hook_failed", extra={"error": type(error).__name__}, exc_info=True)

    def start_claimed_schedule(self, run: Run) -> None:
        """Spawn a scheduled run claimed from its home chat's queue.

        The plan, timezone and desktop/provider start failure are
        decided at claim time (``scheduled_launch``); the finalize,
        failure streak and push are the scheduled ones, exactly as
        when the slot spawned directly. The run holds its
        scheduled-concurrency slot from when its row was stored
        until it ends, queue wait included.
        """
        claim = scheduled_claim(
            self._path,
            run,
            self._settings.provider,
            self._desktop_ready,
            self._plans.chat_plan,
            self._plans.choice,
        )
        plan = claim.plan
        if self._settings.provider == "opencode-go":
            # Go gets only the snapshotted schedule prompt and no tools
            # (task 374); the claim's desktop/provider failure stands. A
            # resume run stores no prompt of its own: it never runs empty.
            current = current_chat_text(self._path, run)
            if current is None and claim.failure is None:
                claim = replace(
                    claim, failure=StartFailure("No current Go schedule prompt was found.", False)
                )
            plan = RunPlan(
                PublicGoPrompt(
                    current or "",
                    with_tools=False,
                    attachments=current_chat_attachments(
                        self._path,
                        self._settings.attachments_dir,
                        run.require_conversation_id(),
                        run.id,
                    ),
                ),
                None,
                keep_event,
                claim.plan.choice,
            )
        self._queue.track(run.id, schedule_id=run.schedule_id)
        plan = replace(plan, due=self._queue.take_due(run.id))
        self._spawn(run, plan, claim.failure, True, self._finalize(), "scheduled")

    def offer(self, due: DueSlot) -> None:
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
        if not self.blocked(due.schedule):
            self._queue.offer(due)

    def hook(self, schedule_id: str, payload: str) -> HookCall:
        """Start a schedule now for an admitted signed hook call.

        The call shares the scheduled concurrency queue with due
        slots, so it waits behind them instead of jumping the cap,
        and waits out the scheduler hold with them. It claims no
        slot: the schedule's own timing is untouched. The launcher
        raises ``EngineClosing`` once shutdown has begun, before
        anything is queued.
        """
        call = HookCall(schedule_id, payload)
        self._queue.offer(call)
        return call

    def run_now(self, schedule_id: str) -> RunNowCall:
        """Run a schedule once now for the owner's Run now.

        Shares the scheduled concurrency queue with due slots and hook
        calls, so it waits its turn instead of jumping the cap. It claims
        no slot: the schedule's own timing is untouched. The route
        refuses it while the scheduler hold is on.
        """
        call = RunNowCall(schedule_id)
        self._queue.offer(call)
        return call

    def blocked(self, schedule: ScheduleOut) -> bool:
        if schedule.provider == self._settings.provider:
            return False
        key = (schedule.id, schedule.provider)
        if key not in self._blocked_logged:
            self._blocked_logged.add(key)
            logger.warning(
                "schedule_blocked",
                extra={
                    "schedule_id": schedule.id,
                    "provider": schedule.provider,
                    "configured_provider": self._settings.provider,
                },
            )
        return True

    def launch_queued(self, item: QueueItem) -> str | None:
        if isinstance(item, HookCall):
            return self._launch_hook(item)
        if isinstance(item, RunNowCall):
            return self._launch_run_now(item)
        if isinstance(item, QueuedManualResume):
            self._queue.track(item.run_id, schedule_id=item.schedule_id)
            self._advances.advance(item.conversation_id)
            return item.run_id
        return self._launch_scheduled(item)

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
                recorded = record_skipped_schedule(self._path, due)
                logger.info(
                    "schedule_skipped_too_late",
                    extra={"schedule_id": schedule.id, "recorded": recorded},
                )
            return None
        message = MessageRun(
            None, schedule.prompt, schedule.provider, schedule.approval_mode, due, kind="scheduled"
        )
        # Store the queued row in the home chat, then advance that
        # chat: the run claims at once when the chat is idle and
        # waits behind an owner run otherwise. A store failure here
        # leaves the slot unconsumed (the claim transaction rolled
        # back), so the next tick retries; a failure after the claim
        # goes through the chat queue's failed-start ending. The
        # claim reads the schedule as it stands then (timezone,
        # desktop need, model and effort) in scheduled_claim.
        run = enqueue(self._path, message)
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
        self._queue.track(run.id, due)
        self._advances.advance(run.require_conversation_id())
        return run.id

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
        schedule = ScheduleStore(self._path).get(call.schedule_id)
        if schedule is None or not schedule.enabled or self.blocked(schedule):
            call.outcome = "dropped"
            logger.info("hook_dropped", extra={"schedule_id": call.schedule_id})
            return None
        text = hook_run_text(schedule.prompt, call.payload)
        # Never the schedule's mode: see HOOK_APPROVAL_MODE.
        message = MessageRun(
            None, text, schedule.provider, HOOK_APPROVAL_MODE, None, schedule, kind="scheduled"
        )
        failure = self._desktop_failure(schedule)
        plan = self._hook_plan(schedule, text)
        started = self._start(message, failure, plan, True, "scheduled")
        if started is None:
            call.outcome = "dropped"
            logger.info("hook_dropped", extra={"schedule_id": call.schedule_id})
            return None
        self._queue.track(started[0], schedule_id=call.schedule_id)
        call.outcome = "started"
        call.run_id = started[0]
        run = RunStore(self._path).get_run(started[0])
        call.conversation_id = run.conversation_id if run is not None else None
        return started[0]

    def _launch_run_now(self, call: RunNowCall) -> str | None:
        """Launch one Run now from the schedule as it stands now.

        The route already checked the schedule when the call was made; a
        call that waited is checked again here, so one queued while the
        owner paused, deleted or re-pinned the schedule is dropped and
        logged instead of starting. The run is stored queued in the
        schedule's home chat like a due slot, keeping the schedule's own
        approval mode and never claiming a slot.
        """
        schedule = ScheduleStore(self._path).get(call.schedule_id)
        if (
            schedule is None
            or not schedule.enabled
            or self.blocked(schedule)
            or self._scheduler_held()
        ):
            call.outcome = "dropped"
            logger.info("run_now_dropped", extra={"schedule_id": call.schedule_id})
            return None
        message = MessageRun(
            None,
            schedule.prompt,
            schedule.provider,
            schedule.approval_mode,
            None,
            run_now=schedule,
            kind="scheduled",
        )
        run = enqueue(self._path, message)
        if run is None:
            call.outcome = "dropped"
            logger.info("run_now_dropped", extra={"schedule_id": call.schedule_id})
            return None
        self._queue.track(run.id, schedule_id=schedule.id)
        conversation_id = run.require_conversation_id()
        self._advances.advance(conversation_id)
        call.outcome = "started"
        call.run_id = run.id
        call.conversation_id = conversation_id
        return run.id

    def _hook_plan(
        self, schedule: ScheduleOut, text: str
    ) -> Callable[[list[ChatMessage]], RunPlan]:
        if self._settings.provider == "opencode-go":
            # Go gets only the hook turn and no tools, as a claimed
            # scheduled run does (task 374).
            go_plan = RunPlan(
                PublicGoPrompt(text, with_tools=False, attachments=()),
                None,
                keep_event,
                self._plans.choice(schedule),
            )
            return lambda _history: go_plan
        return partial(
            self._plans.chat_plan,
            partial(str, schedule.timezone),
            chat_mode=None,
            scheduled=False,
            choice=self._plans.choice(schedule),
            frame="hook",
        )

    def _desktop_failure(self, schedule: ScheduleOut) -> StartFailure | None:
        if schedule.needs_desktop:
            try:
                self._desktop_ready()
            except DesktopError as error:
                return StartFailure(str(error), True)
        return None
