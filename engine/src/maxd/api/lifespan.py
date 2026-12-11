"""Order device services and the scheduler around a single ASGI lifespan."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager, suppress

from fastapi import FastAPI

from maxd.agent.tools.mcp_server import LocalMcp
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import RunLauncher
from maxd.browser.service import BrowserService
from maxd.live import BrowserLiveHub
from maxd.live.desktop import DesktopLiveHub
from maxd.pairing.state import Pairing
from maxd.schedules.scheduler import FAILURE_BACKOFF_SECONDS, Clock, Scheduler
from maxd.store.goals import ScheduleStore


def engine_lifespan(
    browser: BrowserService,
    live: BrowserLiveHub,
    mcps: tuple[LocalMcp, ...],
    schedules: ScheduleStore,
    runs: RunLauncher,
    clock: Clock,
    schedules_changed: asyncio.Event,
    ideas: IdeaGeneration,
    pairing: Pairing,
    desktop: DesktopLiveHub,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        async with AsyncExitStack() as stack:
            stack.push_async_callback(browser.close)
            stack.push_async_callback(live.close)
            stack.push_async_callback(desktop.close)
            for mcp in mcps:
                await stack.enter_async_context(mcp.sessions.run())
            stack.push_async_callback(runs.close)
            stack.callback(pairing.close)
            pairing.resume()
            runs.resume_queue()
            scheduler = Scheduler(
                schedules,
                runs.scheduled,
                clock,
                schedules_changed,
                ideas.daily,
                FAILURE_BACKOFF_SECONDS,
            )
            worker = asyncio.create_task(scheduler.run(), name="schedule-loop")
            try:
                yield
            finally:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker

    return lifespan
