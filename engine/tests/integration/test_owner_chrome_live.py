"""Live test: attach to the owner's real Chrome (task 554 round 2).

Run on the owner's Mac with Chrome open and remote debugging switched
on at chrome://inspect/#remote-debugging:

    uv run pytest -m live tests/integration/test_owner_chrome_live.py

Chrome asks the owner to click Allow when the test connects; the test
only attaches and detaches, opens no tab and touches no owner tab.
Skipped wherever that Chrome (or the switch) is missing, so the
default suite never waits for an Allow nobody will click.
"""

import asyncio
import sys
from pathlib import Path

import pytest

from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.driver.attach import inspect_chrome
from maxd.browser.modes import default_owner_chrome_dir

pytestmark = pytest.mark.live


def test_attach_to_the_owners_real_chrome(tmp_path: Path) -> None:
    """Task 554 round 2, found on the owner's Mac: Chrome 158 with the
    chrome://inspect switch on 404s /json/version, so owner mode could
    never attach. The identity check is the lock pid listening on the
    port now; this proves the whole attach against that real Chrome."""
    if sys.platform != "darwin":
        pytest.skip("the owner's Chrome runs on macOS")
    data_dir = default_owner_chrome_dir(Path.home())
    state = inspect_chrome(data_dir)
    if not state.remote_debugging:
        pytest.skip(
            "owner Chrome with remote debugging on "
            "(chrome://inspect/#remote-debugging) is not available"
        )
    config = BrowserConfig(
        profile_dir=tmp_path / "profile", runs_dir=tmp_path / "runs", mode="owner"
    )
    session = ChromeSession(config)

    async def run() -> None:
        await session.start()
        await session.close()

    asyncio.run(run())
