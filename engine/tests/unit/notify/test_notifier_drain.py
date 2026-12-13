"""drain returns once every push task has finished, even before its done callback ran."""

import asyncio

from maxd.notify.notifier import drain
from support.waits import HANG_GUARD_SECONDS


async def _push() -> None:
    return None


def test_drain_returns_for_a_finished_task_still_in_the_set() -> None:
    async def scenario() -> None:
        tasks: set[asyncio.Task[None]] = set()
        task = asyncio.Task(_push(), loop=asyncio.get_running_loop(), eager_start=True)
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        assert task.done()
        assert task in tasks
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await drain(tasks)

    asyncio.run(scenario())


def test_drain_waits_for_a_running_task() -> None:
    async def scenario() -> None:
        tasks: set[asyncio.Task[None]] = set()
        finished = asyncio.Event()

        async def slow() -> None:
            await asyncio.sleep(0.05)
            finished.set()

        task = asyncio.create_task(slow())
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await drain(tasks)
        assert finished.is_set()

    asyncio.run(scenario())
