"""Shared message and provider execution for chat and scheduled work."""

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path

from maxd.agent.prompt import BASE_SYSTEM_PROMPT, build_system_prompt
from maxd.desktop.service import DesktopError
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import ChatMessage, Done, Error, Provider, TextDelta
from maxd.schedules.due import DueSlot
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.run_queue import MessageRun, enqueue

logger = logging.getLogger(__name__)


async def _execute_run(
    database_path: Path,
    data_dir: Path,
    provider: Provider | None,
    run: Run,
    history: list[ChatMessage],
    failure: str | None,
) -> None:
    """Drive one run: persist every provider event, then finish the run.

    Without a provider the run fails at once with an ``unavailable`` error
    event. The assistant message is stored only after a ``done`` event, from
    the joined text deltas.
    """
    run_store = RunStore(database_path)
    conversation_store = ConversationStore(database_path)
    run_id, conversation_id = run.id, run.conversation_id
    if provider is None or failure is not None:
        run_store.append_event(
            run_id, Error(code="unavailable", message=failure or "no provider is configured")
        )
        run_store.finish_run(run_id, "error")
        return
    text_parts: list[str] = []
    terminal = False
    try:
        # Read per run: the owner may edit SOUL.md or MEMORY.md while maxd runs.
        contents = MemoryFiles(data_dir, DEFAULT_TEMPLATES_DIR).read()
        system_prompt = build_system_prompt(BASE_SYSTEM_PROMPT, contents.soul, contents.memory)
        async for event in provider.stream(history, system_prompt):
            run_store.append_event(run_id, event)
            if isinstance(event, TextDelta):
                text_parts.append(event.text)
            elif isinstance(event, Done):
                terminal = True
                if text_parts:
                    conversation_store.add_message(
                        conversation_id, "assistant", "".join(text_parts)
                    )
                run_store.finish_run(run_id, "done")
                break
            elif isinstance(event, Error):
                terminal = True
                run_store.finish_run(run_id, "error")
                break
    except Exception:
        logger.exception("run_failed", extra={"run_id": run_id})
        run_store.append_event(run_id, Error(code="transient", message="provider failed"))
        run_store.finish_run(run_id, "error")
        return
    if not terminal:
        run_store.append_event(
            run_id,
            Error(
                code="transient",
                message="provider stream ended without a terminal event",
            ),
        )
        run_store.finish_run(run_id, "error")


class RunLauncher:
    def __init__(
        self, settings: Settings, provider: Provider | None, desktop_ready: Callable[[], None]
    ) -> None:
        self.settings = settings
        self.provider = provider
        self.tasks: set[asyncio.Task[None]] = set()
        # The tasks by run id, so a stop can cancel the one that owns a run.
        self._run_tasks: dict[str, asyncio.Task[None]] = {}
        self._desktop_ready = desktop_ready

    def _launch(self, message: MessageRun, failure: str | None) -> str | None:
        run = enqueue(self.settings.database_path, message)
        if run is None:
            return None
        history = [
            ChatMessage(role=item.role, text=item.text)
            for item in ConversationStore(self.settings.database_path).list_messages(
                run.conversation_id
            )
        ]
        task = asyncio.create_task(
            _execute_run(
                self.settings.database_path,
                self.settings.data_dir,
                self.provider,
                run,
                history,
                failure,
            )
        )
        self.tasks.add(task)
        self._run_tasks[run.id] = task
        task.add_done_callback(lambda done: self._forget(run.id, done))
        return run.id

    def _forget(self, run_id: str, _task: asyncio.Task[None]) -> None:
        """Drop a finished task from both registries."""
        self.tasks.discard(_task)
        self._run_tasks.pop(run_id, None)

    def interactive(self, conversation_id: str, text: str) -> str | None:
        return self._launch(
            MessageRun(conversation_id, text, self.settings.provider, "full_auto", None), None
        )

    def _scheduled_error(self, due: DueSlot) -> str | None:
        schedule = due.schedule
        if schedule.provider != self.settings.provider:
            return (
                f"Schedule requires {schedule.provider}; "
                f"Max is configured for {self.settings.provider}."
            )
        if schedule.approval_mode == "ask_risky":
            return (
                "Scheduled work that requires approvals is not available yet. No action was taken."
            )
        if schedule.needs_desktop:
            try:
                self._desktop_ready()
            except DesktopError as error:
                return str(error)
        return None

    def scheduled(self, due: DueSlot) -> None:
        schedule = due.schedule
        message = MessageRun(None, schedule.prompt, schedule.provider, schedule.approval_mode, due)
        self._launch(message, self._scheduled_error(due))

    async def stop(self, run_id: str, message: str) -> str:
        """Stop one run: cancel its task, then record the reason on it.

        Returns ``missing`` when no run has this id, ``not_running`` when it
        has already finished, and ``stopped`` otherwise. A run with no task,
        such as one queued before a restart, is recorded as stopped too.
        """
        run_store = RunStore(self.settings.database_path)
        if run_store.get_run(run_id) is None:
            return "missing"
        task = self._run_tasks.get(run_id)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        run = run_store.get_run(run_id)
        if run is None or run.status not in ("queued", "running"):
            return "not_running"
        run_store.interrupt_run(run_id, message)
        return "stopped"

    async def stop_all(self, message: str) -> list[str]:
        """Stop every run in flight and return the ids that stopped."""
        run_store = RunStore(self.settings.database_path)
        stopped: list[str] = []
        for run in run_store.list_in_flight():
            if await self.stop(run.id, message) == "stopped":
                stopped.append(run.id)
        return stopped

    async def close(self) -> None:
        active = tuple(self.tasks)
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
