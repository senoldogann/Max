"""Build the plan a chat, scheduled or hook run starts with.

Split out of ``run_launch`` (tasks 328 and 369) so that file and the
chat queue stay under the size rule.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from functools import partial
from typing import Literal

from maxd.agent.history import HistoryTurn, build_history
from maxd.agent.local_time import system_zone
from maxd.agent.prompt import TOOL_FREE_BASE_PROMPT, base_system_prompt, chat_working_prompt
from maxd.agent.prompt_version import PROMPT_VERSION
from maxd.api.chat_history import current_chat_attachments
from maxd.api.go_run import GoTools, PublicGoPrompt
from maxd.api.run_execute import RunPlan, RunToolAccess, StartFailure, keep_event, owner_prompt
from maxd.model_choice import ModelChoice, resolve_choice
from maxd.providers.base import ChatMessage, ProviderPrompt
from maxd.schedules.models import ApprovalMode, ScheduleOut
from maxd.settings import Settings
from maxd.store import Message, Run
from maxd.store.chat_queue import current_chat_text
from maxd.store.history import read_history_summary, store_history_summary
from maxd.store.reply_quotes import current_prompt_text
from maxd.store.run_resume import resume_note_for
from maxd.store.skills import Skill
from maxd.turn_location import decode_location


def _with_resume_note(plan: RunPlan, note: str) -> RunPlan:
    """The same plan, with the resume note appended to its system prompt."""
    prompt = plan.prompt

    def briefed() -> ProviderPrompt:
        built = prompt()
        return ProviderPrompt(built.history, built.system.rstrip() + "\n\n" + note + "\n")

    return replace(plan, prompt=briefed)


class RunPlans:
    """The launcher's plan builders, on its settings, tool access and clock."""

    def __init__(
        self,
        settings: Settings,
        access: RunToolAccess | None,
        go_tools: GoTools | None,
        now: Callable[[], datetime],
    ) -> None:
        self._settings = settings
        self._access = access
        self._go_tools = go_tools
        self._now = now

    def chat_plan(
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
            else base_system_prompt(self._settings.provider)
        )
        prompt = partial(
            owner_prompt,
            self._settings.data_dir,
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

    def history(self, conversation_id: str, messages: list[Message]) -> list[ChatMessage]:
        """The history a run receives: stored turns with their tool digests,
        older turns folded into the conversation's stored summary once the
        budget passes (task 338). A fold is stored before the run starts,
        so the next run reuses it instead of folding the same turns again.
        """
        path = self._settings.database_path
        turns = [
            HistoryTurn(
                message.id,
                message.role,
                message.text,
                message.tool_digest,
                location=decode_location(message.location_json),
            )
            for message in messages
        ]
        summary, through = read_history_summary(path, conversation_id)
        window = build_history(turns, summary, through)
        if window.folded:
            store_history_summary(path, conversation_id, window.summary, window.summary_through)
        return window.messages

    def choice(self, schedule: ScheduleOut | None) -> ModelChoice:
        """A scheduled run may pin its own model and effort; a chat follows the settings."""
        if schedule is None:
            return self._settings.claude_choice
        return resolve_choice(self._settings.claude_choice, schedule.model, schedule.effort)

    def go_chat_plan(
        self, run: Run, skill: Skill | None, failure: StartFailure | None
    ) -> tuple[RunPlan, StartFailure | None]:
        """Go gets only the current message, never the chat's history.

        Steered corrections included: a follow-up restates what it
        needs (task 374).
        """
        path = self._settings.database_path
        current = current_chat_text(path, run)
        if skill is not None:
            failure = StartFailure("Skill is not available on this provider.", False)
        elif current is None:
            failure = StartFailure("No current Go chat message was found.", False)
        prompt = PublicGoPrompt(
            current_prompt_text(path, run, current) if current is not None else "",
            with_tools=self._go_tools is not None,
            attachments=current_chat_attachments(
                path, self._settings.attachments_dir, run.require_conversation_id(), run.id
            ),
        )
        plan = RunPlan(prompt, self._go_tools, keep_event, self._settings.claude_choice)
        return plan, failure

    def owner_chat_plan(self, run: Run, history: list[ChatMessage]) -> RunPlan:
        """An owner chat run's plan, briefed with the resume note if it resumes."""
        note = resume_note_for(self._settings.database_path, run.id)
        if note is not None and (not history or history[-1].role != "user"):
            # A resume stores no owner message; the provider still needs
            # the history to end with a user turn.
            history.append(ChatMessage("user", "Continue the interrupted task."))
        plan = self.chat_plan(
            system_zone, history, run.approval_mode, False, self._settings.claude_choice
        )
        if note is not None:
            plan = _with_resume_note(plan, note)
        return plan
