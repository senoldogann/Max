"""Unit tests: each run has its own browser lock (task 196).

A run in a long ``browser_check`` (up to two minutes) must not hold another
run's browser tools, because each run works on its own page.
"""

import asyncio
from pathlib import Path
from typing import cast

import pytest

from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.profile.errors import BrowserInUseError
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.waits import HANG_GUARD_SECONDS


class _FakeSession:
    def __init__(self) -> None:
        self.closed: list[str] = []
        self.all_closed = False
        self.active_run_id: str | None = None

    def generation(self, run_id: str) -> int:
        return 0

    def has_page(self, run_id: str) -> bool:
        return run_id not in self.closed and not self.all_closed

    def active_run(self) -> str | None:
        return self.active_run_id

    async def start(self) -> None:
        return None

    async def close_page(self, run_id: str) -> None:
        self.closed.append(run_id)

    async def hide_cursor(self, run_id: str) -> None:
        return None

    async def close(self) -> None:
        self.all_closed = True


def _service() -> BrowserService:
    config = BrowserConfig(
        profile_dir=Path("/tmp/max-test-profile"), runs_dir=Path("/tmp/max-test-runs")
    )
    fake = cast(ChromeSession, _FakeSession())
    return BrowserService(config, fake, HANDOFF_KEEP_SECONDS)


def _service_in(tmp_path: Path) -> tuple[BrowserService, _FakeSession]:
    config = BrowserConfig(profile_dir=tmp_path / "chrome-profile", runs_dir=tmp_path / "runs")
    fake = _FakeSession()
    return BrowserService(config, cast(ChromeSession, fake), HANDOFF_KEEP_SECONDS), fake


def test_each_run_has_its_own_lock() -> None:
    service = _service()
    assert service.actions("run-a") is service.actions("run-a")
    assert service.actions("run-a") is not service.actions("run-b")


def test_a_long_action_in_one_run_does_not_hold_another_run() -> None:
    async def run() -> None:
        service = _service()
        holding = asyncio.Event()
        released = asyncio.Event()

        async def long_check() -> None:
            async with service.actions("run-a"):
                holding.set()
                await released.wait()

        task = asyncio.create_task(long_check())
        await holding.wait()

        async def other_run() -> None:
            async with service.actions("run-b"):
                return

        # A shared lock would make this wait for asyncio.wait_for to time out.
        await asyncio.wait_for(other_run(), HANG_GUARD_SECONDS)
        released.set()
        await task

    asyncio.run(run())


def test_a_closed_run_drops_its_lock() -> None:
    async def run() -> None:
        service = _service()
        lock = service.actions("run-a")
        await service.close_run("run-a")
        assert service.actions("run-a") is not lock

    asyncio.run(run())


def test_profile_work_refuses_while_a_run_action_is_in_flight() -> None:
    """Found in the task 555 review: profile work closed a run's session.

    A run's first browser action holds its actions lock before its tab
    exists, so the lock alone must refuse the import/sign-in window;
    an idle session is still closed for the profile work.
    """

    async def run() -> None:
        service = _service()
        async with service.actions("run-a"):
            with pytest.raises(BrowserInUseError):
                async with service.profile_work(lambda: False):
                    pass
        async with service.profile_work(lambda: False):
            pass

    asyncio.run(run())


def test_switching_profile_refuses_while_a_run_owns_a_tab(tmp_path: Path) -> None:
    """Found in the task 556 review: switching closed Chrome under a run.

    A run between actions still owns its tab, so the switch must refuse
    and leave both the session and the persisted choice as they are;
    once no run owns a tab the switch goes through.
    """

    async def run() -> None:
        service, fake = _service_in(tmp_path)
        fake.active_run_id = "run-a"
        with pytest.raises(BrowserInUseError):
            await service.set_profile("incognito")
        assert not fake.all_closed
        assert next(view.name for view in await service.profiles() if view.in_use) == "default"
        fake.active_run_id = None
        views = await service.set_profile("incognito")
        assert next(view.name for view in views if view.in_use) == "incognito"
        assert fake.all_closed

    asyncio.run(run())
