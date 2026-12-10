"""Shared message and provider execution for chat and scheduled work."""

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from maxd.agent.prompt import BASE_SYSTEM_PROMPT, build_system_prompt
from maxd.desktop.service import DesktopError
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import ChatMessage, Done, Error, Provider, TextDelta
from maxd.schedules.due import DueSlot
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.run_queue import MessageRun, enqueue

logger = logging.getLogger(__name__)

#: The message that ends a run the owner stopped.
STOPPED_MESSAGE = "Stopped by the owner."

#: What stopping one run found: stopped, unknown id, or already finished.
StopOutcome = Literal["stopped", "unknown", "finished"]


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
    except asyncio.CancelledError:
        # A stop cancels this task; the terminal event is written by the
        # stop path once the task is dead, so the run never gets two.
        raise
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
        self._run_tasks: dict[str, asyncio.Task[None]] = {}
        self._desktop_ready = desktop_ready

    def _task_done(self, task: asyncio.Task[None]) -> None:
        """Drop a finished run task from both indexes."""
        self.tasks.discard(task)
        for run_id, owned in list(self._run_tasks.items()):
            if owned is task:
                del self._run_tasks[run_id]
                return

    async def stop(self, run_id: str) -> StopOutcome:
        """Stop one in-flight run: cancel its task, then end it once.

        The run task is the only writer of natural terminal events, so
        once the cancelled task is dead its status is final: a run that
        finished while the stop was handled reports ``finished`` instead
        of growing a second terminal event. Cancelling the task also ends
        the provider stream, which kills the provider child process.
        """
        run_store = RunStore(self.settings.database_path)
        run = run_store.get_run(run_id)
        if run is None:
            return "unknown"
        if run.status in ("done", "error"):
            return "finished"
        task = self._run_tasks.get(run_id)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if run_store.try_interrupt_run(run_id, STOPPED_MESSAGE):
            return "stopped"
        return "finished"

    async def stop_all(self) -> list[str]:
        """Stop every in-flight run and return the stopped ids, oldest first.

        This ends runs; it does not pause schedules, so a stopped schedule
        still fires at its next slot.
        """
        stopped: list[str] = []
        for run in RunStore(self.settings.database_path).list_in_flight():
            if await self.stop(run.id) == "stopped":
                stopped.append(run.id)
        return stopped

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
        task.add_done_callback(self._task_done)
        return run.id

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

    async def close(self) -> None:
        active = tuple(self.tasks)
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
