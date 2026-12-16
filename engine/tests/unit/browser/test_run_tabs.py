"""Unit tests: a run's tab closes at run end, and a tab held for the owner stays (task 138)."""

import asyncio
from pathlib import Path
from typing import cast

from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.service import BrowserService


class _FakeSession:
    def __init__(self) -> None:
        self.closed: list[str] = []
        self.all_closed = False
        self.close_complete = True

    def generation(self, run_id: str) -> int:
        return 0

    def has_page(self, run_id: str) -> bool:
        return run_id not in self.closed and not self.all_closed

    async def start(self) -> None:
        return None

    async def close_page(self, run_id: str) -> None:
        self.closed.append(run_id)

    async def hide_cursor(self, run_id: str) -> None:
        return None

    async def close(self) -> bool:
        self.all_closed = True
        return self.close_complete


def _service(fake: _FakeSession, keep: float) -> BrowserService:
    config = BrowserConfig(
        profile_dir=Path("/tmp/max-test-profile"), runs_dir=Path("/tmp/max-test-runs")
    )
    return BrowserService(config, cast(ChromeSession, fake), keep)


def test_each_run_has_its_own_view_and_tab() -> None:
    fake = _FakeSession()
    service = _service(fake, 0.05)
    assert service.view("run-a", str) is service.view("run-a", str)
    assert service.view("run-a", str) is not service.view("run-b", str)
    assert service.has_tab("run-a")
    asyncio.run(service.close_run("run-a"))
    assert fake.closed == ["run-a"]
    assert not service.has_tab("run-a")
    assert service.has_tab("run-b")


def test_a_handoff_keeps_the_tab_until_the_timeout() -> None:
    async def run() -> None:
        fake = _FakeSession()
        service = _service(fake, 0.05)
        service.hold_for_owner("run-a")
        await service.close_run("run-a")
        assert fake.closed == []
        assert service.has_tab("run-a")
        await asyncio.sleep(0.12)
        assert fake.closed == ["run-a"]

    asyncio.run(run())


def test_engine_close_drops_a_waiting_tab() -> None:
    async def run() -> None:
        fake = _FakeSession()
        service = _service(fake, 60)
        service.hold_for_owner("run-a")
        await service.close_run("run-a")
        await service.close()
        assert service.handoff_count == 0
        assert fake.all_closed

    asyncio.run(run())


def test_a_released_hold_closes_the_tab_at_run_end() -> None:
    async def run() -> None:
        fake = _FakeSession()
        service = _service(fake, 0.05)
        service.hold_for_owner("run-a")
        service.release_hold("run-a")
        await service.close_run("run-a")
        assert fake.closed == ["run-a"]
        assert service.handoff_count == 0

    asyncio.run(run())


def test_late_hold_does_not_resurrect_a_closed_run() -> None:
    """M42 in the state-machine audit: a check can return after Stop closed its tab."""

    async def run() -> None:
        service = _service(_FakeSession(), 60)
        await service.close_run("run-a")
        service.hold_for_owner("run-a")
        await service.close_run("run-a")
        assert service.handoff_count == 0

    asyncio.run(run())


def test_a_run_end_forgets_its_safari_tab() -> None:
    """Review of task 634 (nit): the Safari desk is shared by every run, and
    forget() was never called when a run ended; only its LRU cap bounded it."""

    async def run() -> None:
        service = _service(_FakeSession(), 60)

        async def front(script: str, argv: tuple[str, ...]) -> str:
            return '{"window": 1, "tab": 1, "url": "https://a.example/", "tabs": []}'

        service.safari._runner = front  # pyright: ignore[reportPrivateUsage]
        await service.safari.front("run-a")
        assert service.safari.pinned("run-a") is not None
        await service.close_run("run-a")
        assert service.safari.pinned("run-a") is None

    asyncio.run(run())


def test_a_reset_closes_chrome_and_held_tabs_and_stays_usable() -> None:
    """review-386 finding 4: the owner erase removed the profile under a running
    Chrome; the reset it now awaits first must close Chrome, forget a tab held
    for the owner, and leave the service open for the next run."""

    async def run() -> None:
        fake = _FakeSession()
        service = _service(fake, 60.0)
        _ = service.view("run-a", str)
        service.hold_for_owner("run-a")
        await service.close_run("run-a")
        await service.reset()
        assert fake.all_closed
        fake.all_closed = False
        service.hold_for_owner("run-b")
        await service.close_run("run-b")
        # Still open: a new hold is kept, as it was before the reset.
        assert service.has_tab("run-b")
        assert fake.closed == []

    asyncio.run(run())


def test_a_reset_reports_an_incomplete_chrome_close() -> None:
    """dot's audit (task 724, finding 1): the session close timed out on
    both handles, yet ``reset`` returned ``True`` at its own bound, so
    the erase never named ``chrome-profile`` in ``failed_paths``."""

    async def run() -> None:
        fake = _FakeSession()
        fake.close_complete = False
        service = _service(fake, 60.0)
        assert await service.reset() is False
        fake.close_complete = True
        assert await service.reset() is True

    asyncio.run(run())
