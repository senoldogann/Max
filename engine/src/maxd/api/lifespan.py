"""Order device services and the scheduler around a single ASGI lifespan."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager, suppress
from datetime import datetime
from functools import partial
from typing import cast

from fastapi import FastAPI

from maxd.agent.local_time import system_zone
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import RunLauncher
from maxd.approvals.broker import ApprovalBroker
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
from maxd.vault.store import VaultStore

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
    approvals: ApprovalBroker,
    vault: VaultStore,
    background: tuple[BackgroundLoop, ...] = (),
    *,
    esc_enabled: bool,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        # Settle any vault write a crash left between the Keychain and
        # the row, before runs resume and can stage a new entry. A
        # vault failure never blocks startup; the journal stays for
        # the next start (task 427).
        try:
            await vault.reconcile()
        except Exception as error:
            logger.warning("vault_reconcile_failed", extra={"error": type(error).__name__})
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
            updates = cast(
                HealthUpdateProbe | None, getattr(app.state, "health_update_probe", None)
            )
            nightly = NightlyHealth(runs.settings, runs.erase_gate, system_zone, updates)

            async def check_builtin(now: datetime) -> None:
                ideas.tick_push()
                await asyncio.gather(ideas.daily(now), nightly.check(now))

            scheduler = Scheduler(
                schedules,
                runs.scheduled,
                clock,
                schedules_changed,
                check_builtin,
                FAILURE_BACKOFF_SECONDS,
            )
            if approvals.notify is not None:

                def can_send() -> bool:
                    return not runs.stopping() and not scheduler.hold_paused()

                ideas.daily_push = approvals.notify.daily_ideas(
                    ideas.store, runs.settings.database_path, clock.now, ideas.zone, can_send
                )
            stack.push_async_callback(ideas.stop_push)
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
