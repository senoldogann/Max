"""Shutdown does not spin on a finished stop task whose done callback is pending."""

import asyncio
from pathlib import Path

from maxd.api.run_limits import RUN_LIMITS
from maxd.api.run_progress_stop import NoProgressStop
from maxd.api.run_shutdown import LauncherWork, wind_down
from maxd.api.run_stop import RunStopper
from maxd.api.run_tabs import RunTabCloser
from maxd.api.run_watchdogs import RunWatchdogs, StopOutcome
from maxd.desktop.keep_awake import KeepAwake
from maxd.providers.base import Error
from maxd.store import Run


class _Assertion:
    def take(self) -> int:
        return 0

    def release(self) -> int:
        return 0


async def _no_end(run_id: str, event: Error) -> StopOutcome:
    raise AssertionError("no run is ended in this test")


async def _no_schedule_end(run: Run, event: Error) -> None:
    raise AssertionError("no schedule is ended in this test")


def _work(stops: NoProgressStop) -> LauncherWork:
    return LauncherWork(
        stopper=RunStopper(
            Path("unused.db"),
            lambda run_id: None,
            lambda task: False,
            lambda run_id: None,
            lambda run_id: None,
            _no_schedule_end,
            lambda run_id: None,
        ),
        run_tasks={},
        watchdogs=RunWatchdogs(RUN_LIMITS, _no_end),
        shutdown_cancelled=set(),
        stop_alls=set(),
        progress_stops=stops,
        push_tasks=set(),
        tabs=RunTabCloser(None),
        keep_awake=KeepAwake(_Assertion(), None),
    )


def test_wind_down_returns_when_a_finished_stop_task_is_still_listed() -> None:
    """Found by the queue's engine run on PR #731 (task 629): the progress
    watchdog test hung in ``wind_down`` about one run in ten.

    ``gather`` of only finished tasks completes eagerly, so a stop task that
    ended in the same loop pass as shutdown was gathered without a yield, its
    done callback never ran, and the loop spun for good.
    """
    stops = NoProgressStop(Path("unused.db"), _no_end, lambda: None)

    async def scenario() -> None:
        async def finished() -> None:
            return None

        task = asyncio.create_task(finished())
        stops.tasks.add(task)

        async def shutdown_when_finished() -> None:
            await task  # Wakes before the done callback registered below.
            await wind_down(_work(stops))

        runner = asyncio.create_task(shutdown_when_finished())
        await asyncio.sleep(0)  # The runner now waits on the task.
        task.add_done_callback(stops._done)  # pyright: ignore[reportPrivateUsage]
        await asyncio.wait_for(runner, timeout=60.0)

    asyncio.run(scenario())
    assert stops.tasks == set()
