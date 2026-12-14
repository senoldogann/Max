"""Unit tests: owner-mode detach and per-run sessions (task 554 review).

Allow is per connection: leaving owner mode detaches once no run uses
the owner's Chrome, switching to owner always verifies the attach, and
every per-run call keeps the run's own session across a mode switch.
"""

import asyncio
from contextlib import suppress
from pathlib import Path
from typing import cast

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.browser.driver import BrowserConfig, BrowserDriverError, ChromeSession
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.driver.types import ElementRef
from maxd.browser.modes import BrowserMode, ModeStore
from maxd.browser.pool import SessionFactory
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.gates import FullAutoGate


class _FakeSession:
    def __init__(self, mode: BrowserMode) -> None:
        self.mode = mode
        self.starts = 0
        self.closed = False
        self.closed_pages: list[str] = []
        # Set by a test to hold start() open, like Chrome waiting for
        # the owner to click Allow.
        self.start_gate: asyncio.Event | None = None
        self.start_entered = asyncio.Event()

    def generation(self, run_id: str) -> int:
        return 0

    def has_page(self, run_id: str) -> bool:
        return False

    def active_run(self) -> str | None:
        return None

    async def start(self) -> None:
        self.starts += 1
        self.start_entered.set()
        if self.start_gate is not None:
            await self.start_gate.wait()

    async def close_page(self, run_id: str) -> None:
        self.closed_pages.append(run_id)

    async def close(self) -> None:
        self.closed = True

    @property
    def files(self) -> object:
        return _FakeFiles()

    async def navigate(self, run_id: str, url: str) -> str:
        raise BrowserDriverError("no page in the fake")

    async def current_url(self, run_id: str) -> str:
        return "https://example.com/"

    async def served_from(self, run_id: str) -> str | None:
        return None

    async def approved_snapshot(self, run_id: str, approved: ApprovedRead) -> object:
        raise BrowserDriverError("no page in the fake")

    async def on_page(self, run_id: str, work: object) -> object:
        raise BrowserDriverError("no page in the fake")


class _FakeFiles:
    def started(self, run_id: str) -> int:
        return 0

    async def wait_started(self, run_id: str, before: int, timeout_s: float) -> None:
        return None

    async def finish(self, run_id: str, timeout_s: float) -> None:
        return None


def _service(
    tmp_path: Path, made: list[_FakeSession], owner_start_gate: asyncio.Event | None = None
) -> BrowserService:
    def factory(mode: BrowserMode) -> ChromeSession:
        session = _FakeSession(mode)
        if mode == "owner":
            session.start_gate = owner_start_gate
        made.append(session)
        return cast(ChromeSession, session)

    config = BrowserConfig(profile_dir=tmp_path / "chrome-profile", runs_dir=tmp_path / "runs")
    return BrowserService(
        config,
        None,
        HANDOFF_KEEP_SECONDS,
        mode_store=ModeStore.in_data_dir(tmp_path),
        session_factory=cast(SessionFactory, factory),
    )


def test_leaving_owner_mode_detaches_and_reattaches_afresh(tmp_path: Path) -> None:
    """Task 554 review: Allow is per connection. Leaving owner mode
    detaches once no run uses it, set_mode(owner) always verifies the
    attach, and switching back attaches a fresh session."""
    made: list[_FakeSession] = []
    service = _service(tmp_path, made)

    async def run() -> None:
        await service.set_mode("owner")
        first_owner = made[-1]
        assert first_owner.starts == 1
        # Already owner: still verifies/attaches.
        await service.set_mode("owner")
        assert first_owner.starts == 2
        # Leaving owner mode with no run in it detaches and drops it.
        await service.set_mode("own")
        assert first_owner.closed
        # Switching back makes and starts a fresh owner session.
        await service.set_mode("owner")
        assert made[-1] is not first_owner
        assert made[-1].mode == "owner" and made[-1].starts == 1
        await service.close()

    asyncio.run(run())


def test_owner_detach_waits_for_the_last_run(tmp_path: Path) -> None:
    """Task 554 review: a run still working in the owner's Chrome keeps
    the connection across a mode switch; its end detaches."""
    made: list[_FakeSession] = []
    service = _service(tmp_path, made)

    async def run() -> None:
        await service.set_mode("owner")
        owner = made[-1]
        service.view("run-a")
        await service.set_mode("own")
        assert not owner.closed
        # The run's session is still the owner's, started on demand.
        assert await service.session_for("run-a") is cast(ChromeSession, owner)
        await service.close_run("run-a")
        assert owner.closed
        await service.close()

    asyncio.run(run())


def test_run_ending_during_the_allow_wait_does_not_detach_the_fresh_owner(
    tmp_path: Path,
) -> None:
    """Task 554 round 2 review: set_mode(owner) holds the lifecycle
    while start() waits for the owner to click Allow, and the mode
    only becomes owner after. An own-mode run ending in that window
    must not detach the fresh owner session, or set_mode would still
    answer owner and the next run would make Chrome ask Allow again."""
    made: list[_FakeSession] = []
    gate = asyncio.Event()
    service = _service(tmp_path, made, owner_start_gate=gate)

    async def run() -> None:
        service.view("run-own")  # bound to Max's own Chrome
        switching = asyncio.create_task(service.set_mode("owner"))
        while len(made) < 2:
            await asyncio.sleep(0)
        owner = made[-1]
        await owner.start_entered.wait()
        ending = asyncio.create_task(service.close_run("run-own"))
        # Give the ending run every chance to detach early.
        for _ in range(10):
            await asyncio.sleep(0)
        assert not owner.closed
        gate.set()
        assert await switching == "owner"
        await ending
        assert service.mode == "owner"
        assert not owner.closed
        assert owner.starts == 1
        await service.close()

    asyncio.run(run())


def test_session_for_keeps_the_run_session_across_a_switch(tmp_path: Path) -> None:
    """Task 554 review: per-run calls use the run's session, not the
    current mode's; only a new view takes the current mode."""
    made: list[_FakeSession] = []
    service = _service(tmp_path, made)

    async def run() -> None:
        own_view = service.view("run-own")
        await service.set_mode("owner")
        owner_view = service.view("run-owner")
        assert own_view.session is not owner_view.session
        assert await service.session_for("run-own") is own_view.session
        assert await service.session_for("run-owner") is owner_view.session
        await service.set_mode("own")
        assert await service.session_for("run-owner") is owner_view.session
        await service.close()

    asyncio.run(run())


def test_per_run_tools_keep_the_run_session_after_a_switch(tmp_path: Path) -> None:
    """Task 554 review: navigate, look, fill_secret and the masked
    screenshot start the run's session, not the current mode's, when
    the mode switched mid-run."""
    made: list[_FakeSession] = []
    service = _service(tmp_path, made)
    run = RunContext("run-a", "full_auto", None, "chat")

    async def run_all() -> None:
        service.view("run-a")  # bound to Max's own Chrome
        await service.set_mode("owner")
        own, owner = made[0], made[1]
        own.starts = owner.starts = 0
        tools = BrowserTools(service, FullAutoGate())  # type: ignore[arg-type]
        await tools.navigate(run, {"url": "https://example.com/"})
        assert (own.starts, owner.starts) == (1, 0)
        await tools.look(run, {})
        assert (own.starts, owner.starts) == (2, 0)
        files = BrowserFileTools(service, FullAutoGate(), None)  # type: ignore[arg-type]
        run.activity.add_secret("hunter2")
        await files.screenshot(run, {})
        # The gated read and the mask both start the run's session.
        assert (own.starts, owner.starts) == (4, 0)
        with suppress(BrowserDriverError):
            await service.fill_secret(
                "run-a",
                "e1",
                ElementRef("textbox", "Password"),
                "example.com",
                "hunter2",
                "https://example.com/",
                lambda: True,
            )
        assert (own.starts, owner.starts) == (5, 0)
        await service.close()

    asyncio.run(run_all())
