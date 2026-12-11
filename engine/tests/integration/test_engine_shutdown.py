"""Integration test: lifespan shutdown with a browser page open (task 198).

On the owner's Mac maxd took 10.6 s from SIGTERM to shutdown complete with
Chrome open. This starts the real app, opens a real page plus the live
screencast, and asserts leaving the lifespan stays well under 3 s.
"""

import asyncio
import time
from pathlib import Path

from maxd.api.app import create_app_with_browser
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.settings import Settings


def test_shutdown_with_browser_page_open_is_fast(tmp_path: Path) -> None:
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
        async with app.router.lifespan_context(app):
            session = await browser.session()
            await session.navigate("run-shutdown", "data:text/html,<title>x</title>hello")
            assert session.active_run() == "run-shutdown"
            await app.state.live_browser.subscribe(800, 600, None)
            started = time.monotonic()
        return time.monotonic() - started

    elapsed = asyncio.run(run())
    assert elapsed < 3.0, f"lifespan shutdown took {elapsed:.2f}s with a browser open"
