"""Background memory passes: launcher-owned, with no conversation.

A reflection pass learns from quiet chats; the review pass that
follows it shares this slot. Their run rows carry no conversation and
persist their kind (``runs.kind`` is the discriminator Activity and
the other filters key on, never a NULL conversation), so they never
appear in Activity, are never owner-recovered, and write no reply.
The launcher owns the task exactly like a chat run's, so Stop,
stop-all, the watchdog and shutdown all reach it; at most one
background memory pass — reflection or review — is in flight at a
time, and it counts toward no other concurrency cap.

Slice 1 is the seam only: ``work`` defaults to a no-op and no provider
is called. The trigger, input selection and prompt slices pass the
real pass as ``work``; that call must stay inside this launcher-owned
task, never outside it.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from pathlib import Path
from typing import Any, Literal

from maxd.api.run_limits import RunKind
from maxd.providers.base import Done
from maxd.store import Run, RunStore

logger = logging.getLogger(__name__)

#: The pass itself, run inside the launcher-owned task.
type MemoryBackgroundWork = Callable[[Run], Awaitable[None]]
#: Back-compat name for the reflection entry point's work.
type ReflectionWork = MemoryBackgroundWork

#: Registers a run task with the launcher (watchdog, keep-awake, done
#: callback): ``RunLauncher._spawn_task``.
type SpawnTask = Callable[[Run, Coroutine[Any, Any, None], RunKind], asyncio.Task[None]]

type MemoryBackgroundKind = Literal["memory_reflection", "memory_review"]


class MemoryBackgroundRuns:
    """Starts background memory passes under one single-flight slot.

    Reflection and review serialize here: ``start`` returns ``None``
    while either is in flight. ``paused`` is the launcher's queue
    pause (closing, stop-all or an erase): a pass that started while
    stop-all was still stopping its snapshot would escape it and keep
    running after Stop everything, so none starts while paused,
    exactly as the chat and scheduled queues start nothing then.
    Closing and erasing already refuse in the entry point; this is
    what covers stop-all.
    """

    def __init__(self, database_path: Path, spawn: SpawnTask, paused: Callable[[], bool]) -> None:
        self._database_path = database_path
        self._spawn = spawn
        self._paused = paused
        self._active: asyncio.Task[None] | None = None

    def start(
        self, kind: MemoryBackgroundKind, work: MemoryBackgroundWork | None = None
    ) -> str | None:
        """Start one pass of ``kind``, or ``None`` while one is in flight or paused."""
        if self._paused():
            return None
        if self._active is not None and not self._active.done():
            return None
        run = RunStore(self._database_path).create_run(None, kind)
        passing = self._pass(run, work)
        try:
            self._active = self._spawn(run, passing, kind)
        except Exception as error:
            # The row is already committed as ``running``; without this
            # it would sit in flight until a restart recovered it, as
            # ``RunLauncher._start`` handles for a message run.
            passing.close()
            logger.error(
                "memory_background_start_failed",
                extra={"run_id": run.id, "kind": kind, "error_type": type(error).__name__},
            )
            RunStore(self._database_path).try_interrupt_run(run.id, "maxd could not start this run")
            raise
        return run.id

    async def _pass(self, run: Run, work: MemoryBackgroundWork | None) -> None:
        """Run the pass, then end the row ``done`` with no reply.

        A failure propagates: the launcher's done callback ends the row
        as a crash, and a Stop or the watchdog ends it with their own
        event first. Either way the terminal write finds no
        conversation and writes no message.
        """
        if work is not None:
            await work(run)
        # The slot covers the work, not the row write (task 947): the
        # finalize below runs in a thread, so holding the slot until
        # this task ends would refuse a pass requested after the row
        # already reads final. Release first; a failure above keeps
        # the slot until the task ends, as before.
        if self._active is asyncio.current_task():
            self._active = None
        store = RunStore(self._database_path)
        await asyncio.to_thread(store.finish_existing_run, run, Done(), "")
