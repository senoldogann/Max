"""Shutdown's gather loop lets done callbacks run (task 392 queue check).

Found in the merge queue: ``test_repeated_failing_calls_nudge_ask_and_stop_the_run``
hung in ``launcher.close()``. A progress stop had finished, but its done callback
(which drops it from ``progress_stops.tasks``) had not run yet. ``asyncio.gather``
of already-done tasks returns without suspending, so ``wind_down`` spun on the
loop condition forever and the callback never got its turn.
"""

import asyncio

from maxd.api.run_shutdown import gather_settled


async def _nothing() -> None:
    return None


def test_a_loop_waiting_on_a_done_callback_ends() -> None:
    async def scenario() -> int:
        tasks: set[asyncio.Task[None]] = set()
        task = asyncio.create_task(_nothing())
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        # The task finishes in this turn; its done callback is queued, not run.
        await asyncio.sleep(0)
        assert task.done() and tasks
        passes = 0
        while tasks and passes < 50:
            passes += 1
            await gather_settled(tuple(tasks))
        return passes

    passes = asyncio.run(scenario())
    assert passes == 1
