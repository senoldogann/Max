"""Order device services and the scheduler around a single ASGI lifespan."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager, suppress
from datetime import datetime
from typing import cast

from fastapi import FastAPI

from maxd.agent.local_time import system_zone
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import RunLauncher
from maxd.attachments.limits import SWEEP_INTERVAL_SECONDS
from maxd.attachments.sweep import sweep_forever
from maxd.browser.service import BrowserService
from maxd.browser.teach_service import TeachService
from maxd.live import BrowserLiveHub
from maxd.live.desktop import DesktopLiveHub
from maxd.nightly_health import HealthUpdateProbe, NightlyHealth
from maxd.pairing.state import Pairing
from maxd.schedules.scheduler import FAILURE_BACKOFF_SECONDS, Clock, Scheduler
from maxd.store.attachments import AttachmentStore
from maxd.store.goals import ScheduleStore

logger = logging.getLogger(__name__)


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
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with AsyncExitStack() as stack:
            stack.push_async_callback(timed_step("browser", browser.close))
            stack.push_async_callback(timed_step("browser_teach", teach.close))
            stack.push_async_callback(timed_step("live_browser", live.close))
            stack.push_async_callback(timed_step("live_desktop", desktop.close))
            for mcp in mcps:
                await stack.enter_async_context(mcp.sessions.run())
            stack.push_async_callback(timed_step("runs", runs.close))
            stack.callback(pairing.close)
            pairing.resume()
            runs.resume_queue()
            updates = cast(
                HealthUpdateProbe | None, getattr(app.state, "health_update_probe", None)
            )
            nightly = NightlyHealth(runs.settings, runs.erase_gate, system_zone, updates)

            async def check_builtin(now: datetime) -> None:
                await asyncio.gather(ideas.daily(now), nightly.check(now))

            scheduler = Scheduler(
                schedules,
                runs.scheduled,
                clock,
                schedules_changed,
                check_builtin,
                FAILURE_BACKOFF_SECONDS,
            )
            sweeper = asyncio.create_task(
                sweep_forever(attachments, SWEEP_INTERVAL_SECONDS), name="attachment-sweep"
            )
            worker = asyncio.create_task(scheduler.run(), name="schedule-loop")
            try:
                yield
            finally:
                worker.cancel()
                sweeper.cancel()
                for task in (worker, sweeper):
                    with suppress(asyncio.CancelledError):
                        await task

    return lifespan
