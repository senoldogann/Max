"""Turn approval and run events into pushes; a failure never reaches the run."""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable, Coroutine
from typing import Any

from maxd.activity import prompt_excerpt
from maxd.approvals.types import Approval
from maxd.json_types import JsonObject
from maxd.notify.live_activity_plan import RunOrigin
from maxd.notify.live_activity_wiring import LiveActivityWiring
from maxd.notify.payloads import (
    MESSAGES_CODE_BODY_KEY,
    MESSAGES_READ_BODY_KEY,
    approval_payload,
    blocked_payload,
    chat_failed_payload,
    chat_finished_payload,
    cut_on_word,
    disabled_payload,
    failed_payload,
    finished_payload,
    has_command_row,
    secret_payload,
    soul_changed_payload,
)
from maxd.notify.sender import PushOptions, PushSender
from maxd.providers.base import Done, Error
from maxd.run_watchers import RunWatchers
from maxd.schedules.rules import MAX_CONSECUTIVE_SCHEDULE_FAILURES
from maxd.secret_requests.types import SecretRequest
from maxd.store import DeviceTokenStore, Run
from maxd.store.goals import ScheduleStore

logger = logging.getLogger(__name__)

#: Provider error codes that mean the provider's usage window is used up.
BLOCKED_CODES: tuple[str, ...] = ("quota", "reset")
#: Chat failures the owner is not told about: an interrupted chat is the
#: owner's own Stop (or the engine restarting, which recovery reports on
#: its own), and a used-up window has its own once-per-window push.
SILENT_CHAT_CODES: frozenset[str] = frozenset({"interrupted", *BLOCKED_CODES})
FINISHED_SUMMARY_LIMIT = 160
#: A push that needs neither an expiry nor a collapse id.
PLAIN = PushOptions(None, None)
#: How many recent runs remember that they already pushed a SOUL.md change.
SOUL_RUNS_REMEMBERED = 64


async def drain(tasks: set[asyncio.Task[None]]) -> None:
    """Wait until no task in the set is still running.

    A finished task leaves the set only when its done callback runs, and
    gathering tasks that are all finished returns without yielding to the
    loop, so waiting on the whole set could spin forever. Only unfinished
    tasks are awaited; a push started meanwhile is picked up by the next
    pass.
    """
    while pending := [task for task in tasks if not task.done()]:
        await asyncio.gather(*pending, return_exceptions=True)


def _messages_body_loc(approval: Approval) -> tuple[str, tuple[str, ...]] | None:
    """The localized push body for a Messages read approval (task 611)."""
    if approval.tool == "messages_read":
        return (MESSAGES_READ_BODY_KEY, ())
    if approval.tool == "one_time_code" and approval.title_args.site:
        return (MESSAGES_CODE_BODY_KEY, (approval.title_args.site,))
    return None


class PushNotifier:
    """Send one push per event to every paired device that has a token."""

    def __init__(
        self,
        sender: PushSender,
        devices: DeviceTokenStore,
        schedules: ScheduleStore,
        approval_seconds: float,
        watchers: RunWatchers,
        *,
        live_activity: LiveActivityWiring | None = None,
    ) -> None:
        self._sender = sender
        self._devices = devices
        self._schedules = schedules
        self._approval_seconds = approval_seconds
        self._watchers = watchers
        self._live_activity = live_activity
        self._blocked: str | None = None
        self._desktop_blocked: str | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._soul_runs: deque[str] = deque(maxlen=SOUL_RUNS_REMEMBERED)

    async def approval_needed(self, approval: Approval) -> None:
        """Tell every device that this approval waits, until the approval expires."""
        self._poke_if_desired(approval.run_id)
        expires = int(time.time() + self._approval_seconds)
        self._start(
            lambda: approval_payload(
                approval.id,
                approval.summary,
                approval.run_id,
                approval.conversation_id,
                approval.categories,
                actionable=not has_command_row(approval.details),
                body_loc=_messages_body_loc(approval),
            ),
            PushOptions(expires, approval.id),
        )

    async def secret_needed(self, request: SecretRequest) -> None:
        """Tell every device a secret card waits, until the card expires.

        The push names the site that asked and nothing else; the value
        the owner types never rides a push.
        """
        self._poke_if_desired(request.run_id)
        expires = int(time.time() + self._approval_seconds)
        self._start(
            lambda: secret_payload(request.id, request.site, request.conversation_id),
            PushOptions(expires, request.id),
        )

    async def desktop_blocked(self, record: Run, message: str, owner_visible: bool) -> None:
        """Tell the owner why a desktop run could not start, once per cause.

        A desktop readiness failure is never a used-up usage window, so it
        carries no reset time.
        """
        self._poke_if_desired(record.id)
        if owner_visible and self._claim_desktop_window(message):
            self._start(
                lambda: blocked_payload(record.id, record.conversation_id, message, None), PLAIN
            )

    async def run_ended(
        self,
        record: Run,
        event: Done | Error,
        reply: str,
        owner_visible: bool,
        schedule_failures: int | None = None,
    ) -> None:
        """Push a run that ended to the devices that did not watch it.

        A chat run pushes its finished reply, or why it failed, once and
        only when no device holds its event stream: a device reading the
        stream already has the reply on screen. A chat the owner stopped
        and a used-up usage window stay silent here, since the stop is the
        owner's own act and the window has its own push.

        ``schedule_failures`` is the schedule's failure streak after
        this run, counted by the caller whether or not pushes are on:
        the first failure after a success pushes once, the rest of
        the streak stays silent, and the failure that switches the
        schedule off pushes the final message. A blocked run keeps
        its own once-per-window push and never feeds the streak.
        """
        # Before every early return: the activity ends even when no
        # alert push is owed (silent, blocked and invisible endings).
        self._poke_if_desired(record.id)
        if isinstance(event, Error):
            if not owner_visible:
                return
            if event.code in BLOCKED_CODES:
                if self._claim_window(event.message):
                    message = event.message
                    self._start(
                        lambda: blocked_payload(
                            record.id, record.conversation_id, message, event.resets_at
                        ),
                        PLAIN,
                    )
            elif record.schedule_id is None:
                if event.code not in SILENT_CHAT_CODES:
                    self._push_chat_failure(record, event.message)
            elif schedule_failures == 1:
                title = self._title(record)
                self._start(
                    lambda: failed_payload(
                        record.id, record.conversation_id, record.schedule_id, title
                    ),
                    PLAIN,
                )
            elif (
                schedule_failures is not None
                and schedule_failures >= MAX_CONSECUTIVE_SCHEDULE_FAILURES
            ):
                title = self._title(record)
                self._start(
                    lambda: disabled_payload(
                        record.id, record.conversation_id, record.schedule_id, title
                    ),
                    PLAIN,
                )
            return
        # A run that finished means the provider answers again: the usage
        # window is over, so the next used-up window pushes again even when
        # the provider words it the same way.
        self._blocked = None
        if self._needs_desktop(record):
            self._desktop_blocked = None
        if record.schedule_id is None:
            if owner_visible:
                self._push_chat_finish(record, reply)
            return
        title = self._title(record)
        summary = cut_on_word(reply, FINISHED_SUMMARY_LIMIT) or None
        self._start(
            lambda: finished_payload(record.id, record.conversation_id, title, summary), PLAIN
        )

    def soul_changed(self, run_id: str, conversation_id: str) -> None:
        """Tell the owner once per run that it changed SOUL.md; later writes in
        the same run send nothing."""
        if run_id in self._soul_runs:
            return
        self._soul_runs.append(run_id)
        self._start(lambda: soul_changed_payload(run_id, conversation_id), PLAIN)

    def live_activity_spawned(self, run: Run, kind: RunOrigin, owner_visible: bool) -> None:
        """Register a spawn with the wiring; synchronous, non-raising, and
        ineligible spawns (tidy, text job, owner-invisible) change nothing."""
        wiring = self._live_activity
        if wiring is not None and wiring.spawned(run, kind, owner_visible):
            self._poke_activity()

    def start_live_activity_sweep(self) -> None:
        """End activities a previous process left, in the background."""
        if self._live_activity is not None:
            self._track_activity(self._live_activity.startup_sweep())

    async def wait_idle(self) -> None:
        """Wait for the pushes still in flight; tests and close use this."""
        await drain(self._tasks)

    async def close(self) -> None:
        """Stop the activity tick, finish pushes in flight, release clients."""
        if self._live_activity is not None:
            await self._live_activity.close()
        await self.wait_idle()
        await self._sender.aclose()

    def _poke_if_desired(self, run_id: str) -> None:
        """Refresh the activity now when this event is the desired run's."""
        wiring = self._live_activity
        if wiring is not None and wiring.is_desired(run_id):
            self._poke_activity()

    def _poke_activity(self) -> None:
        """Start the guarantee tick and pump once; hooks are immediacy,
        the tick re-derives within seconds whatever a hook missed."""
        wiring = self._live_activity
        if wiring is None:
            return
        try:
            wiring.start_tick()
        except RuntimeError as error:  # no running loop; next hook covers
            logger.warning("live_activity_poke_failed", extra={"error": type(error).__name__})
            return
        self._track_activity(wiring.pump())

    def _track_activity(self, work: Coroutine[Any, Any, None]) -> None:
        try:
            task = asyncio.create_task(work)
        except RuntimeError as error:
            work.close()
            logger.warning("live_activity_poke_failed", extra={"error": type(error).__name__})
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _push_chat_failure(self, record: Run, message: str) -> None:
        """Tell the owner why a chat reply failed, unless a device read it."""
        if self._watchers.claim_unwatched(record.id):
            self._start(
                lambda: chat_failed_payload(record.id, record.conversation_id, message), PLAIN
            )

    def _push_chat_finish(self, record: Run, reply: str) -> None:
        """Tell the owner a chat reply arrived, unless a device read it."""
        if self._watchers.claim_unwatched(record.id):
            summary = cut_on_word(reply, FINISHED_SUMMARY_LIMIT) or None
            self._start(
                lambda: chat_finished_payload(record.id, record.conversation_id, summary), PLAIN
            )

    def _claim_window(self, message: str) -> bool:
        """One blocked push per usage window.

        The window starts with the first blocked run and ends when any run
        finishes; within it, a new provider message still counts as new.
        """
        if message == self._blocked:
            return False
        self._blocked = message
        return True

    def _claim_desktop_window(self, message: str) -> bool:
        """One blocked push per desktop cause, until a desktop run succeeds."""
        if message == self._desktop_blocked:
            return False
        self._desktop_blocked = message
        return True

    def _needs_desktop(self, record: Run) -> bool:
        schedule = self._schedules.get(record.schedule_id) if record.schedule_id else None
        return schedule is not None and schedule.needs_desktop

    def _title(self, record: Run) -> str | None:
        """The prompt excerpt for the finished push, or nothing when the
        schedule is gone: the phone then shows its localized fallback."""
        schedule = self._schedules.get(record.schedule_id) if record.schedule_id else None
        prompt = prompt_excerpt(schedule.prompt) if schedule is not None else ""
        return prompt or None

    def _start(self, build: Callable[[], JsonObject], options: PushOptions) -> None:
        task = asyncio.create_task(self._deliver(build, options))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _deliver(self, build: Callable[[], JsonObject], options: PushOptions) -> None:
        # Building and reading the store happens here, so a store error stays
        # inside this task and never becomes an unretrieved task exception.
        try:
            payload = build()
            targets = self._devices.push_targets()
        except Exception as error:
            logger.warning("push_skipped", extra={"error": type(error).__name__}, exc_info=True)
            return
        for target in targets:
            try:
                delivery = await self._sender.send(
                    target.token, target.environment, options, payload
                )
            except Exception as error:
                # A push must never fail the run that caused it.
                logger.warning("push_failed", extra={"error": type(error).__name__})
                continue
            if delivery == "unregistered":
                try:
                    self._devices.clear_push_token(target.token)
                except Exception as error:
                    logger.warning(
                        "push_clear_failed", extra={"error": type(error).__name__}, exc_info=True
                    )
