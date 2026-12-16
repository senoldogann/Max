"""The launcher's entry points, split out of ``run_launch`` for size.

Every entry point refuses while closing (or, for a due slot, while an
erase runs) before it delegates to the collaborator that owns the
work; ``RunLauncher`` supplies the collaborators and the refusal.
"""

import asyncio
import logging
from collections.abc import Callable

from maxd.agent.instant.admission import MessageSource
from maxd.api.run_chat_queue import ChatQueue
from maxd.api.run_execute import RunToolAccess
from maxd.api.run_feed import FeedOutcome, FeedRuns
from maxd.api.run_private import PrivateRuns
from maxd.api.run_reflection import MemoryBackgroundRuns, ReflectionWork
from maxd.api.run_scheduled import ScheduledRuns
from maxd.api.run_stop_all import StopAll
from maxd.api.scheduled_queue import HookCall, RunNowCall
from maxd.api.text_job import TextJob
from maxd.erase_gate import EraseGate
from maxd.reply_to import ReplyTarget
from maxd.schedules.due import DueSlot
from maxd.settings import Settings
from maxd.store.chat_queue import ChatAdmission, SkillInvocation, admit_chat_message
from maxd.teardown import finish_teardown
from maxd.turn_location import TurnLocation


class LauncherEntries:
    """Entry points mixed into ``RunLauncher``; see ``run_launch``."""

    _chats: ChatQueue
    _private: PrivateRuns
    _memory_background: MemoryBackgroundRuns
    _schedules: ScheduledRuns
    _feed: FeedRuns
    erase_gate: EraseGate
    stops: StopAll
    settings: Settings

    def refuse_when_closing(self) -> None:
        """Refuse new work while closing or erasing; the launcher's own."""
        raise NotImplementedError

    def consolidate(self, access: RunToolAccess, snapshot: str) -> asyncio.Task[None]:
        """Start the memory tidy run (see ``PrivateRuns.consolidate``); refused while closing."""
        self.refuse_when_closing()
        return self._private.consolidate(access, snapshot)

    def text_job(self, job: TextJob) -> str | None:
        """Track a tool-free private run (see ``PrivateRuns.text_job``); refused while closing."""
        self.refuse_when_closing()
        return self._private.text_job(job)

    def memory_reflection(self, work: ReflectionWork | None = None) -> str | None:
        """Start a memory reflection pass (see ``run_reflection``); refused
        while closing, and ``None`` while a background memory pass is
        in flight or stop-all is stopping (a pass must not escape its
        snapshot). The review pass will share this same slot."""
        self.refuse_when_closing()
        return self._memory_background.start("memory_reflection", work)

    def memory_review(self, work: ReflectionWork | None = None) -> str | None:
        """Start a memory review pass (task 546); refused while closing,
        and ``None`` while a background memory pass is in flight or
        stop-all is stopping, sharing reflection's single-flight slot."""
        self.refuse_when_closing()
        return self._memory_background.start("memory_review", work)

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
        location: TurnLocation | None = None,
        source: MessageSource | None = None,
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
            reply_to=reply_to,
            location=location,
            source=source,
        )
        if admission is not None and (admission.created or (skill is None and not literal)):
            self._chats.dispatch(conversation_id)
        return admission.run_id if admission is not None else None

    async def submit_message(
        self, chat: str, write: Callable[[], ChatAdmission | None], *, release_replay: bool
    ) -> str | None:
        """Serialize preflight, admission and claim with earlier sends and Stop.
        Cancellation while waiting writes nothing; once the worker starts,
        wait through disconnects until a durable message has a queue owner.
        """

        async def submit() -> str | None:
            admission = await asyncio.to_thread(write)
            if admission is not None and (admission.created or release_replay):
                await self._chats.dispatch_request(chat)
            return admission.run_id if admission else None

        self.refuse_when_closing()
        async with self.stops.admissions:
            self.refuse_when_closing()
            return await finish_teardown(
                submit(),
                on_failure=lambda error: logging.getLogger(__name__).error(
                    "chat_send_failed_after_disconnect", extra={"error": type(error).__name__}
                ),
            )

    def revise(self, conversation_id: str, message_id: str, text: str | None) -> str | None:
        """Cut the chat back to one message and answer it (see ``ChatQueue.revise``)."""
        self.refuse_when_closing()
        return self._chats.revise(conversation_id, message_id, text)

    def resume_run(self, run_id: str) -> tuple[str, str | None]:
        """Resume a cut-off run at the owner's request (see ``ChatQueue.resume_run``)."""
        self.refuse_when_closing()
        return self._chats.resume_run(run_id)

    def scheduled(self, due: DueSlot) -> None:
        """Fire one due slot (see ``ScheduledRuns.offer``); none fires during an erase.

        A slot stop everything failed to skip never fires: its offer
        retries the skip instead (``StopAll.held_skip``, task 785).
        """
        if not self.erase_gate.up and not self.stops.held_skip(due):
            self._schedules.offer(due)

    def generate_feed(self) -> tuple[FeedOutcome, str | None]:
        """Start a feed Generate run (see ``FeedRuns.generate``); refused while closing."""
        self.refuse_when_closing()
        return self._feed.generate()

    def hook(self, schedule_id: str, payload: str) -> HookCall:
        """Queue an admitted hook call (see ``ScheduledRuns.hook``); refused while closing."""
        self.refuse_when_closing()
        return self._schedules.hook(schedule_id, payload)

    def run_now(self, schedule_id: str) -> RunNowCall:
        """Queue an owner Run now (see ``ScheduledRuns.run_now``); refused while closing."""
        self.refuse_when_closing()
        return self._schedules.run_now(schedule_id)
