"""Speed budget: leaving the lifespan with a browser page and live view open.

On the owner's Mac maxd once took 10.6 s from SIGTERM to shutdown complete with
Chrome open. The budget is 3 s. Every shutdown step is checked without a clock
in ``tests/integration/test_engine_shutdown.py``; this times the exit and only
holds on a quiet machine, so it runs with ``uv run pytest -m perf``.
"""

import asyncio
import time
from pathlib import Path
from typing import cast

import pytest

from maxd.api.app import create_app_with_browser
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.live import BrowserLiveHub
from maxd.settings import Settings
from support.waits import HANG_GUARD_SECONDS

pytestmark = pytest.mark.perf

SHUTDOWN_BUDGET_SECONDS = 3.0


def test_shutdown_with_browser_page_open_stays_under_budget(tmp_path: Path) -> None:
    async def run() -> float:
        settings = Settings(data_dir=tmp_path / "data")
        browser = BrowserService(
            BrowserConfig(
                profile_dir=tmp_path / "profile",
                runs_dir=tmp_path / "runs",
                channel=None,
                headless=True,
            ),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        app = create_app_with_browser(settings, None, browser)
        hub = cast(BrowserLiveHub, app.state.live_browser)
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            async with app.router.lifespan_context(app):
                session = await browser.session()
                await session.navigate("run-shutdown", "data:text/html,<title>x</title>hello")
                assert session.active_run() == "run-shutdown"
                await hub.subscribe(800, 600, None)
                assert hub.is_capturing
                started = time.monotonic()
            return time.monotonic() - started

    elapsed = asyncio.run(run())
    print(f"lifespan shutdown with a browser page and live view open: {elapsed:.3f} s")
    assert elapsed < SHUTDOWN_BUDGET_SECONDS, f"shutdown took {elapsed:.2f} s"
