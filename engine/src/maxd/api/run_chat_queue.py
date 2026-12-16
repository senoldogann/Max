"""The interactive chat queue: admit, claim, advance and resume chat runs.

Split out of ``run_launch`` (tasks 328 and 369) so that file stays under
the size rule; ``RunLauncher`` delegates its chat entry points here. The
store calls tests patch on ``run_launch`` (the claim, the waiting-chat
list, the chat finalize) arrive as callbacks that look the name up
there at call time.
"""

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from maxd.agent.instant.admission import InstantFacts, MessageSource, instant_intent
from maxd.agent.instant.grammar import InstantIntent
from maxd.api.chat_advance import ChatAdvances
from maxd.api.chat_history import chat_history
from maxd.api.run_execute import FinalizeRun, RunPlan, RunToolAccess, StartFailure
from maxd.api.run_limits import RunKind
from maxd.api.run_plans import RunPlans
from maxd.api.scheduled_queue import ScheduledQueue
from maxd.providers.base import ChatMessage, Error
from maxd.providers.user_input import skill_user_input
from maxd.reply_to import ReplyTarget
from maxd.run_error_detail import STOPPED_MESSAGE
from maxd.settings import Settings
from maxd.store import Run, RunStore
from maxd.store.chat_queue import (
    SkillInvocation,
    admit_chat_message,
    current_chat_message,
    current_chat_text,
)
from maxd.store.message_revise import revise_message
from maxd.store.run_resume import (
    claim_manual_resume,
    load_cut_off,
    provider_supports_resume,
    resume_note_for,
)
from maxd.store.skills import Skill, SkillStore
from maxd.turn_location import TurnLocation

# The launcher's own logger: the split moved this code, not the name its
# records carry, and tests attach their handlers to ``run_launch.logger``.
logger = logging.getLogger("maxd.api.run_launch")


class QueuedStartFailed(Exception):
    """A claim failed to spawn; its run is interrupted or that write is retrying."""


#: Spawns a claimed run: ``RunLauncher._spawn``.
type Spawn = Callable[[Run, RunPlan, StartFailure | None, bool, FinalizeRun, RunKind], object]


@dataclass(frozen=True, slots=True)
class ChatSeams:
    """The store calls the chat queue makes, resolved at call time.

    ``claim`` takes the oldest waiting message of a chat (the flag says
    whether a scheduled row may claim), ``waiting`` lists the chats with
    a waiting message, and ``finalize`` returns the finalize a chat run
    spawns with.
    """

    claim: Callable[[Path, str, bool], Run | None]
    waiting: Callable[[Path], list[str]]
    finalize: Callable[[], FinalizeRun]


class ChatQueue:
    """One run per chat at a time, the rest waiting in order.

    Also keeps the waiting runs a stop everything snapshot could not end,
    by conversation, in snapshot order (task 473, decision D): they must
    never start afterwards, so the next advance of their chat ends them
    instead of claiming them. In memory only: no store column carries the
    mark across a restart.
    """

    def __init__(
        self,
        settings: Settings,
        plans: RunPlans,
        advances: ChatAdvances,
        scheduled: ScheduledQueue,
        paused: Callable[[], bool],
        scheduler_held: Callable[[], bool],
        skills_enabled: Callable[[], bool],
        spawn: Spawn,
        start_schedule: Callable[[Run], None],
        after_resume: Callable[[], None],
        seams: ChatSeams,
    ) -> None:
        self._settings = settings
        self._plans = plans
        self._advances = advances
        self._scheduled = scheduled
        self._paused = paused
        self._scheduler_held = scheduler_held
        self._skills_enabled = skills_enabled
        self._spawn = spawn
        self._start_schedule = start_schedule
        self._after_resume = after_resume
        self._seams = seams
        self._held_waiting: dict[str, list[str]] = {}

    def interactive(
        self,
        conversation_id: str,
        text: str,
        message_id: str | None,
        attachment_ids: tuple[str, ...],
        skill: SkillInvocation | None,
        literal: bool,
        reply_to: ReplyTarget | None = None,
        location: TurnLocation | None = None,
        source: MessageSource | None = None,
    ) -> str | None:
        admission = admit_chat_message(
            self._settings.database_path,
            conversation_id,
            text,
            self._settings.provider,
            message_id,
            attachment_ids,
            skill=skill,
            reply_to=reply_to,
            location=location,
            source=source,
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
            self._advances.release(conversation_id)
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
        run_id = revise_message(
            self._settings.database_path,
            self._settings.attachments_dir,
            conversation_id,
            message_id,
            text,
            self._settings.provider,
            self._settings.media_dir,
        )
        if run_id is not None:
            self._advances.release(conversation_id)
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
            self.advance(conversation_id)
        except (sqlite3.OperationalError, OSError) as error:
            self._advances.advance_failed(conversation_id, error)

    def hold(self, run: Run) -> None:
        """Remember a waiting run whose stop everything end write failed."""
        if run.conversation_id is None:
            return  # A reflection run waits in no chat.
        held = self._held_waiting.setdefault(run.conversation_id, [])
        if run.id not in held:
            held.append(run.id)

    def forget_held(self, run: Run) -> None:
        if run.conversation_id is None:
            return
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
        store = RunStore(self._settings.database_path)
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

    def advance(self, conversation_id: str) -> None:
        if self._paused():
            return
        # Before any claim, on every path that advances a chat (the
        # owner's message, a hand stop, the end retry, a run ending,
        # a resume): a waiting message stop everything could not end
        # is ended here, never claimed.
        self._end_held_waiting(conversation_id)
        path = self._settings.database_path
        # A scheduled row waiting in its home chat stays queued while the
        # hold is on; releasing it resumes the chat (the hold route calls
        # ``resume_queue``), so the row is held, never lost (review 400).
        held = self._scheduler_held()
        while (run := self._seams.claim(path, conversation_id, not held)) is not None:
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
                if self._advances.end_retrying(run.id):
                    return
                continue
            return

    def _start_claimed(self, run: Run) -> None:
        try:
            self._start_queued_chat(run)
        except Exception as error:
            if run.conversation_id is not None:
                self._advances.end_failed_start(run.id, run.conversation_id)
            raise QueuedStartFailed from error

    def end_failed_start(self, run_id: str) -> None:
        store = RunStore(self._settings.database_path)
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
            self._start_schedule(run)
            return
        settings = self._settings
        if run.conversation_id is None:
            raise ValueError("a queued chat run has no conversation")
        history = chat_history(
            settings.database_path, settings.attachments_dir, run.conversation_id, run.id
        )
        failure = (
            None
            if run.provider == settings.provider
            else StartFailure(
                f"Chat requires {run.provider}; Max is configured for {settings.provider}.",
                False,
            )
        )
        skill = SkillStore(settings.database_path).invocation_skill(run.id)
        if skill is not None and settings.provider != "opencode-go":
            history, skill_failure = self._skill_history(skill, history)
            failure = skill_failure or failure
        if settings.provider == "opencode-go":
            plan, failure = self._plans.go_chat_plan(run, skill, failure)
        else:
            plan = self._plans.owner_chat_plan(run, history)
            if failure is None:
                # The one place instant admission is decided (task 691).
                plan = replace(plan, instant=self._instant(run, plan, skill))
                if plan.instant is not None:
                    RunStore(settings.database_path).mark_instant(run.id)
        if skill is not None and isinstance(plan.access, RunToolAccess):
            # Search is Max's own gated web_search tool (task 351), so a skill run keeps it;
            # it starts no sub-agents (task 547), so the skill's steps stay its own.
            plan = replace(
                plan,
                access=replace(plan.access, private_diagnostics=True, sub_agents=False),
                keep_tool_digest=False,
            )
        self._spawn(run, plan, failure, True, self._seams.finalize(), "chat")

    def _instant(self, run: Run, plan: RunPlan, skill: Skill | None) -> InstantIntent | None:
        if not self._settings.instant_commands:
            return None
        path = self._settings.database_path
        message = current_chat_message(path, run)
        if message is None:
            return None
        return instant_intent(InstantFacts(
            text=current_chat_text(path, run), source=message.source, origin=message.origin,
            scheduled=run.schedule_id is not None, resume_note=resume_note_for(path, run.id),
            reply_to=message.reply_to, skill=skill is not None, attachments=message.attachments,
            steered=run.steered_into is not None or message.steered,
            provider=self._settings.provider,
            tool_access=isinstance(plan.access, RunToolAccess),
        ))  # fmt: skip

    def _skill_history(
        self, skill: Skill, history: list[ChatMessage]
    ) -> tuple[list[ChatMessage], StartFailure | None]:
        if not self._skills_enabled() or skill.instructions is None:
            return history, StartFailure("Skill is not available on this engine.", False)
        visible = history[-1].text
        prefix = "/" + skill.slug
        if visible != prefix and not visible.startswith(prefix + " "):
            raise ValueError("Skill invocation text does not match the stored revision.")
        words = visible[len(prefix) + 1 :]
        history[-1] = replace(history[-1], text=skill_user_input(skill.instructions, words))
        return history, None

    def resume_run(self, run_id: str) -> tuple[str, str | None]:
        """Resume a cut-off run at the owner's request (task 333).

        Returns ``(outcome, new_run_id)``: ``created``, ``unknown``,
        ``not_resumable``, ``provider_mismatch`` or ``provider_unsupported``
        (neither of the last two consumes the once-only resume). The
        launcher raises ``EngineClosing`` while closing.
        """
        settings = self._settings
        cut_off = load_cut_off(settings.database_path, run_id)
        if cut_off is None:
            return "unknown", None
        if not provider_supports_resume(settings.provider):
            # Refused before the claim, so switching back keeps the resume.
            return "provider_unsupported", None
        if not cut_off.eligible:
            return "not_resumable", None
        if cut_off.run.provider not in (None, settings.provider):
            return "provider_mismatch", None
        new_run_id = claim_manual_resume(
            settings.database_path, run_id, cut_off.note, settings.provider
        )
        if new_run_id is None:
            return "not_resumable", None
        if cut_off.run.conversation_id is None:
            return "not_resumable", None
        # The owner's resume un-holds the chat, as an owner message does.
        self._advances.release(cut_off.run.conversation_id)
        self.advance(cut_off.run.conversation_id)
        return "created", new_run_id

    def resume_except(self, held: frozenset[str], attempt: int) -> None:
        """Advance every waiting chat not in ``held``, then drain the scheduled queue.

        A store error listing the waiting chats retries the chat part on
        the bounded advance schedule; the scheduled drain runs whatever
        the chat part did, so a waiting slot is never stranded by it.
        """
        if self._paused():
            return
        try:
            chats = self._seams.waiting(self._settings.database_path)
        except (sqlite3.OperationalError, OSError) as error:
            self._advances.resume_failed(held, self.resume_except, attempt, error)
        else:
            self._advances.resume_succeeded()
            for chat in chats:
                if chat not in held:
                    self._advances.advance(chat)
        finally:
            self._after_resume()
