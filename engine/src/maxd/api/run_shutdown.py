"""Wind down every run the launcher holds when the engine shuts down.

Split out of ``run_launch`` (tasks 328 and 369) so that file stays under
the size rule; ``RunLauncher.close`` refuses new work, then calls this.
"""

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass

from maxd.api.run_progress_stop import NoProgressStop
from maxd.api.run_stop import RunStopper
from maxd.api.run_tabs import RunTabCloser
from maxd.api.run_watchdogs import RunWatchdogs
from maxd.desktop.keep_awake import KeepAwake


@dataclass(frozen=True, slots=True)
class LauncherWork:
    """Everything still in flight that shutdown must end or wait for.

    The sets and the map are the launcher's own, read live on every
    pass, not copies.
    """

    stopper: RunStopper
    run_tasks: dict[str, asyncio.Task[None]]
    watchdogs: RunWatchdogs
    shutdown_cancelled: set[asyncio.Task[None]]
    stop_alls: set[asyncio.Task[list[str]]]
    progress_stops: NoProgressStop
    push_tasks: set[asyncio.Task[None]]
    tabs: RunTabCloser
    keep_awake: KeepAwake


async def gather_settled(awaitables: tuple[Awaitable[object], ...]) -> None:
    """Gather ``awaitables``, then let their done callbacks run.

    ``gather`` returns without suspending when every awaitable is already
    done, so a loop that waits for a done callback to empty its set would
    spin without the event loop ever running that callback.
    """
    await asyncio.gather(*awaitables, return_exceptions=True)
    await asyncio.sleep(0)


async def wind_down(work: LauncherWork) -> None:
    """Cancel or await every run, stop, push and tab, then drop keep-awake.

    A run being finalized is already cancelled once by its
    finalization; cancelling it again could cut its cleanup short.
    Wait for the finalization instead, so shutdown returns only
    after the terminal state is durable. Cancelling a firing
    watchdog abandons only the watchdog: its finalization is
    shielded and gathered here directly. A stop that arrives after
    this list was taken starts a finalization of its own, so keep
    gathering until none is active; its queue advance is paused
    while closing, so nothing new starts. Every run task cancelled
    here is recorded first, so that stop knows shutdown already
    cancelled it and does not cancel it a second time. A finalization
    can end without ending its run task (the run had already
    finished, or the finalization failed), so the next pass takes
    that task: shutdown never returns with a run task still running.
    A progress stop (task 370) is gathered the same way, chat push
    included; one reported during the drains is gathered there too.
    A stop everything still running is gathered too, so its
    remaining stops finish before shutdown returns; its resume is
    paused while closing, so it starts nothing.
    """
    while True:
        finalizing = work.stopper.finalizing()
        run_tasks = tuple(
            task for run_id, task in work.run_tasks.items() if run_id not in finalizing
        )
        watchdogs = work.watchdogs.active()
        for task in run_tasks:
            if not task.done() and task not in work.shutdown_cancelled:
                work.shutdown_cancelled.add(task)
                task.cancel()
        for task in watchdogs:
            task.cancel()
        await gather_settled(
            (
                *run_tasks,
                *watchdogs,
                *work.stopper.active(),
                *work.stop_alls,
                *work.progress_stops.tasks,
            )
        )
        if not (
            work.stopper.active() or work.run_tasks or work.stop_alls or work.progress_stops.tasks
        ):
            break
    # A crashed run's push is a queued delivery, not durable state, and
    # the notifier method returns before the network is touched, so
    # shutdown drains it instead of leaving a task pending.
    if work.push_tasks:
        await asyncio.gather(*work.push_tasks, return_exceptions=True)
    await work.tabs.drain()
    while work.progress_stops.tasks:
        await gather_settled(tuple(work.progress_stops.tasks))
    work.progress_stops.closed = True
    # Done callbacks may not have run yet; release the assertion here
    # so engine shutdown never leaves it held. Their later run_ended
    # calls are ignored once keep-awake is closed.
    await asyncio.to_thread(work.keep_awake.close)
