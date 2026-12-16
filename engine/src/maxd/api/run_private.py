"""Private runs: the memory tidy and tool-free text jobs.

Split out of ``run_launch`` (tasks 328 and 369) so that file stays under
the size rule. Both run in an engine conversation out of the chat list,
start through ``RunLauncher._start``, and are never shown to the owner.
"""

import asyncio
from functools import partial

from maxd.api.run_execute import RunPlan, RunToolAccess
from maxd.api.run_scheduled import StartRun
from maxd.api.text_job import PrivateReply, TextJob
from maxd.memory.consolidation import PROMPT, SYSTEM_PROMPT, TITLE, tidy_event, tidy_history
from maxd.providers.base import Provider, ProviderPrompt
from maxd.settings import Settings
from maxd.store import ConversationStore
from maxd.store.run_queue import MessageRun


class PrivateRuns:
    """Starts the private runs; the launcher refuses them while closing."""

    def __init__(self, settings: Settings, provider: Provider | None, start: StartRun) -> None:
        self._settings = settings
        self._provider = provider
        self._start = start

    def consolidate(self, access: RunToolAccess, snapshot: str) -> asyncio.Task[None]:
        """Start the memory tidy run in the tidy conversation, on its own tool endpoint.

        The conversation is the one engine conversation every tidy pass
        reuses, out of the chat list; the run's prompt is built from the
        snapshot alone, so earlier passes never become instructions, and
        it records no memory text in its events or reply. The launcher
        raises ``EngineClosing`` once shutdown has begun, before anything
        is written.
        """
        conversation = ConversationStore(self._settings.database_path).engine_conversation(
            TITLE, "memory_tidy"
        )
        message = MessageRun(
            conversation.id, PROMPT, self._settings.provider, "full_auto", None, kind="tidy"
        )
        started = self._start(
            message,
            None,
            lambda _history: RunPlan(
                partial(ProviderPrompt, tidy_history(snapshot), SYSTEM_PROMPT),
                access,
                tidy_event,
                self._settings.claude_choice,
            ),
            False,
            "tidy",
        )
        if started is None:
            raise RuntimeError("The memory consolidation conversation is unavailable")
        return started[1]

    def text_job(self, job: TextJob) -> str | None:
        """Track a tool-free run with private input and validated output.

        The launcher raises ``EngineClosing`` once shutdown has begun,
        before anything is written.
        """
        if self._provider is None or self._settings.provider == "opencode-go":
            return None
        chat = ConversationStore(self._settings.database_path).engine_conversation(
            job.title, job.title_kind
        )
        message = MessageRun(
            chat.id, job.title, self._settings.provider, "ask_risky", None, kind="text_job"
        )
        reply = PrivateReply(job)
        started = self._start(
            message,
            None,
            lambda _history: RunPlan(
                job.prompt, None, reply.keep, self._settings.claude_choice, reply.finish
            ),
            False,
            "text_job",
        )
        return started[0] if started is not None else None
