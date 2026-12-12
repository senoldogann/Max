"""A finalization never cancels a run task a second time (task 349).

Shutdown cancels every run task it can see; a stop that arrives after
that list was taken starts a finalization for an already-cancelling task.
Cancelling again could cut the task's cleanup short, so the finalization
waits for the cancellation already in flight instead.
"""

import asyncio
from collections.abc import Coroutine
from pathlib import Path
from typing import cast

from maxd.api.run_stop import RunStopper
from maxd.providers.base import Error
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.chat_queue import accept_chat_message
from support.run_stop import stop_settings
from support.waits import HANG_GUARD_SECONDS


class CountingTask(asyncio.Task[None]):
    """A run task that records every cancel request, even after it ends."""

    def __init__(self, coro: Coroutine[object, object, None]) -> None:
        super().__init__(coro)
        self.cancel_calls = 0

    def cancel(self, msg: object = None) -> bool:
        self.cancel_calls += 1
        return super().cancel(cast(str | None, msg))


def test_a_finalization_does_not_cancel_an_already_cancelling_task(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = accept_chat_message(settings.database_path, chat.id, "first", "fixture", None)
        assert run_id is not None
        started = asyncio.Event()
        release = asyncio.Event()

        async def held() -> None:
            started.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                await release.wait()
                raise

        task = CountingTask(held())
        advanced: list[str] = []

        async def timed_out(run: Run, event: Error) -> None:
            raise AssertionError("an owner stop never feeds the schedule streak")

        stopper = RunStopper(
            settings.database_path,
            lambda _run_id: task,
            lambda _run_id: None,
            advanced.append,
            timed_out,
        )
        await asyncio.wait_for(started.wait(), HANG_GUARD_SECONDS)
        # Shutdown got there first and cancelled the task once.
        task.cancel()
        await asyncio.sleep(0)
        assert task.cancelling() == 1

        stop = asyncio.create_task(
            stopper.end(run_id, Error(code="interrupted", message="Stopped."))
        )
        release.set()
        assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "stopped"
        assert task.cancel_calls == 1
        assert advanced == [chat.id]
        run = RunStore(settings.database_path).get_run(run_id)
        assert run is not None and run.status == "error"

    asyncio.run(scenario())
