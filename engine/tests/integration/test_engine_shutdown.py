"""Integration test: lifespan shutdown with a browser page open (task 198).

On the owner's Mac maxd took 10.6 s from SIGTERM to shutdown complete with
Chrome open. This starts the real app, opens a real page plus the live
screencast, and checks that leaving the lifespan runs every shutdown step and
stops the capture. It does not time the exit: real Chromium on a loaded
machine is as slow as the machine. The bound on each step is checked on a
virtual clock in ``tests/unit/browser/test_session_close.py`` and
``tests/unit/live/test_browser_hub.py``.
"""

import asyncio
import logging
from pathlib import Path
from typing import cast

import pytest

from maxd.api.app import create_app_with_browser
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.live import BrowserLiveHub
from maxd.settings import Settings
from support.waits import HANG_GUARD_SECONDS


def test_shutdown_with_browser_page_open_closes_every_part(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="maxd.api.lifespan")

    async def run() -> None:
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
        async with asyncio.timeout(HANG_GUARD_SECONDS), app.router.lifespan_context(app):
            session = await browser.session()
            await session.navigate("run-shutdown", "data:text/html,<title>x</title>hello")
            assert session.active_run() == "run-shutdown"
            await hub.subscribe(800, 600, None)
            assert hub.is_capturing
        assert not hub.is_capturing
        assert session.active_run() is None

    asyncio.run(run())
    steps = [
        cast(str, record.__dict__["step"])
        for record in caplog.records
        if record.message == "shutdown_step"
    ]
    # Teach mode detaches its private browser observer before Chrome closes.
    assert steps == ["runs", "live_desktop", "live_browser", "browser_teach", "browser"]
