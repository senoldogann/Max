"""The feed Generate run: the owner's standing prompt, fired now (task 659).

Split out of ``run_launch`` like the private runs. The run is the
launcher's own, through ``RunLauncher._start``, so stop, stop-all, the
watchdog and shutdown own it as they own a scheduled run; no detached
provider call stands beside it. Scheduled plan at Ask Risky, a
schedule's default; tool-free on OpenCode Go (task 374).
"""

from collections.abc import Callable
from functools import partial
from typing import Literal

from maxd.agent.local_time import system_zone
from maxd.api.go_run import PublicGoPrompt
from maxd.api.run_execute import RunPlan, keep_event
from maxd.api.run_plans import RunPlans
from maxd.api.run_scheduled import StartRun
from maxd.providers.base import ChatMessage
from maxd.settings import Settings
from maxd.store.feed import active_feed_run, read_feed_prompt
from maxd.store.run_queue import MessageRun

#: Generate outcome; ``already_running`` carries the run in flight.
type FeedOutcome = Literal["created", "no_prompt", "already_running", "stopping"]


class FeedRuns:
    """Starts feed generate runs; refused inside stop-everything's pause."""

    def __init__(
        self, settings: Settings, plans: RunPlans, start: StartRun, stopping: Callable[[], bool]
    ) -> None:
        self._settings = settings
        self._plans = plans
        self._start = start
        self._stopping = stopping

    def generate(self) -> tuple[FeedOutcome, str | None]:
        """Start one generate run, or name the refusal. Checks and start
        are one synchronous step, so two requests cannot both pass."""
        if self._stopping():
            return "stopping", None
        prompt = read_feed_prompt(self._settings.database_path).prompt
        if prompt is None:
            return "no_prompt", None
        active = active_feed_run(self._settings.database_path)
        if active is not None:
            return "already_running", active
        message = MessageRun(
            None, prompt, self._settings.provider, "ask_risky", None, kind="scheduled", feed=True
        )
        if self._settings.provider == "opencode-go":
            go = RunPlan(
                PublicGoPrompt(prompt, with_tools=False, attachments=()),
                None,
                keep_event,
                self._settings.claude_choice,
            )

            def plan(history: list[ChatMessage]) -> RunPlan:
                return go
        else:
            plan = partial(
                self._plans.chat_plan,
                system_zone,
                chat_mode=None,
                scheduled=True,
                choice=self._plans.choice(None),
            )
        started = self._start(message, None, plan, True, "scheduled")
        if started is None:
            # A feed run opens its own conversation, so enqueue has no
            # vanished chat to report; a None here is a broken invariant.
            raise RuntimeError("The feed generate run could not be stored")
        return "created", started[0]
