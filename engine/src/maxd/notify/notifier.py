"""Turn approval and run events into pushes; a failure never reaches the run."""

import asyncio
import logging

from maxd.activity import prompt_excerpt
from maxd.approvals.types import Approval
from maxd.json_types import JsonObject
from maxd.notify.payloads import approval_payload, blocked_payload, cut_on_word, finished_payload
from maxd.notify.sender import PushSender
from maxd.providers.base import Done, Error
from maxd.store import DeviceTokenStore, Run
from maxd.store.goals import ScheduleStore

logger = logging.getLogger(__name__)

#: Provider error codes that mean the provider's usage window is used up.
BLOCKED_CODES: tuple[str, ...] = ("quota", "reset")
FINISHED_SUMMARY_LIMIT = 160


class PushNotifier:
    """Send one push per event to every paired device that has a token."""

    def __init__(
        self,
        sender: PushSender,
        devices: DeviceTokenStore,
        schedules: ScheduleStore,
    ) -> None:
        self._sender = sender
        self._devices = devices
        self._schedules = schedules
        self._announced: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    async def approval_needed(self, approval: Approval) -> None:
        """Tell every device once that this approval waits for the owner."""
        if approval.id in self._announced:
            return
        self._announced.add(approval.id)
        self._start(approval_payload(approval.id, approval.summary))

    async def run_ended(self, record: Run, event: Done | Error, reply: str) -> None:
        """Push a blocked run, and a scheduled run that finished."""
        if isinstance(event, Error) and event.code in BLOCKED_CODES:
            self._start(blocked_payload(record.id, event.message))
            return
        if isinstance(event, Error) or record.schedule_id is None:
            return
        summary = cut_on_word(reply, FINISHED_SUMMARY_LIMIT) or "Finished."
        self._start(
            finished_payload(record.id, record.conversation_id, self._title(record), summary)
        )

    async def wait_idle(self) -> None:
        """Wait for the pushes still in flight; tests use this."""
        while self._tasks:
            await asyncio.gather(*tuple(self._tasks), return_exceptions=True)

    def _title(self, record: Run) -> str:
        schedule = self._schedules.get(record.schedule_id) if record.schedule_id else None
        prompt = prompt_excerpt(schedule.prompt) if schedule is not None else ""
        return prompt or "Scheduled work"

    def _start(self, payload: JsonObject) -> None:
        task = asyncio.create_task(self._deliver(payload))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _deliver(self, payload: JsonObject) -> None:
        for target in self._devices.push_targets():
            try:
                delivery = await self._sender.send(target.token, payload)
            except Exception as error:
                # A push must never fail the run that caused it.
                logger.warning("push_failed", extra={"error": type(error).__name__})
                continue
            if delivery == "unregistered":
                self._devices.clear_push_token(target.token)
