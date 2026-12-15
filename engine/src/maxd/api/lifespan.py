"""Order device services and the scheduler around a single ASGI lifespan."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager, suppress
from functools import partial

from fastapi import FastAPI

from maxd.agent.tools.mcp_server import LocalMcp
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import RunLauncher
from maxd.attachments.limits import SWEEP_INTERVAL_SECONDS
from maxd.attachments.sweep import sweep_forever
from maxd.browser.service import BrowserService
from maxd.browser.teach_service import TeachService
from maxd.live import BrowserLiveHub
from maxd.live.desktop import DesktopLiveHub
from maxd.pairing.state import Pairing
from maxd.schedules.scheduler import FAILURE_BACKOFF_SECONDS, Clock, Scheduler
from maxd.store.attachments import AttachmentStore
from maxd.store.goals import ScheduleStore

logger = logging.getLogger(__name__)

#: A named loop the engine runs beside the scheduler until it stops.
type BackgroundLoop = tuple[str, Callable[[], Coroutine[object, object, None]]]


def timed_step(step: str, close: Callable[[], Awaitable[None]]) -> Callable[[], Awaitable[None]]:
    """Wrap one shutdown callback so its duration is logged.

    A slow shutdown holds every engine update (the installer waits 30 s), so
    each step names itself: the next slow exit shows where the time went.
    """

    async def run() -> None:
        started = time.monotonic()
        try:
            await close()
        finally:
            logger.info(
                "shutdown_step",
                extra={"step": step, "duration_ms": round((time.monotonic() - started) * 1000, 1)},
            )

    return run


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
    teach: TeachService,
    attachments: AttachmentStore,
    background: tuple[BackgroundLoop, ...] = (),
    *,
    esc_enabled: bool,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        async with AsyncExitStack() as stack:
            stack.push_async_callback(timed_step("browser", browser.close))
            stack.push_async_callback(timed_step("browser_teach", teach.close))
            stack.push_async_callback(timed_step("live_browser", live.close))
            stack.push_async_callback(timed_step("live_desktop", desktop.close))
            for mcp in mcps:
                await stack.enter_async_context(mcp.sessions.run())
            stack.push_async_callback(timed_step("runs", runs.close))
            if esc_enabled:
                await stack.enter_async_context(
                    browser.escape_stop.running(partial(runs.stop, reason="esc_stop"))
                )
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
            sweeper = asyncio.create_task(
                sweep_forever(attachments, SWEEP_INTERVAL_SECONDS), name="attachment-sweep"
            )
            worker = asyncio.create_task(scheduler.run(), name="schedule-loop")
            loops = [asyncio.create_task(loop(), name=name) for name, loop in background]
            try:
                yield
            finally:
                for task in (worker, sweeper, *loops):
                    task.cancel()
                for task in (worker, sweeper, *loops):
                    with suppress(asyncio.CancelledError):
                        await task

    return lifespan
