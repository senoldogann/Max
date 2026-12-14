"""Browser sessions for Max tools and the live view, one tab per run.

One session per browser mode (task 554): Max's own Chrome by default, or
the owner's already open Chrome. The pool makes the other mode's session on
first use, so switching modes needs no restart; a run keeps the session its
view was made on, and new runs work in the newly chosen Chrome. Leaving
owner mode detaches from the owner's Chrome once no run uses it, so the
Allow the owner clicked is per connection, never kept for the engine's
life.
"""

import asyncio
import dataclasses
import logging
from collections.abc import Callable

from playwright.async_api import CDPSession, Page

from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.driver.extensions import ExtensionLoader
from maxd.browser.driver.fill_secret import FillSecretResult, fill_secret_field
from maxd.browser.driver.types import ElementRef
from maxd.browser.modes import MODE_OWN, MODE_OWNER, BrowserMode, ModeStore
from maxd.browser.pool import SessionFactory, SessionPool
from maxd.browser.view import BrowserView
from maxd.live.handoff import OwnerControl

logger = logging.getLogger(__name__)

#: How long the page of a run that ended while the owner still has to act
#: on it (a human check handed over) stays open.
HANDOFF_KEEP_SECONDS = 600.0

#: Whole-service shutdown budget (task 198). Runs are cancelled before this
#: in the lifespan, so no run should still hold its actions lock; close does
#: not wait for them, and the bound only guards against a wedged session
#: close holding exit open.
CLOSE_TIMEOUT_SECONDS = 7.0


class BrowserServiceClosed(RuntimeError):
    """The browser service has already shut down."""


class BrowserService:
    def __init__(
        self,
        config: BrowserConfig,
        session: ChromeSession | None,
        handoff_keep_seconds: float,
        mode_store: ModeStore | None = None,
        session_factory: SessionFactory | None = None,
    ) -> None:
        self._lifecycle = asyncio.Lock()
        self._run_locks: dict[str, asyncio.Lock] = {}
        self._config = config
        self._mode: BrowserMode = config.mode
        self._mode_store = mode_store

        def default_factory(mode: BrowserMode) -> ChromeSession:
            return ChromeSession(dataclasses.replace(config, mode=mode))

        factory: SessionFactory = session_factory or default_factory
        self._pool = SessionPool(factory, first=session, first_mode=config.mode)
        self._views: dict[str, BrowserView] = {}
        # The extension loader of Max's own profile. Reading it makes no
        # session; loading through it starts Max's own Chrome (task 554).
        self._extensions = ExtensionLoader(config.profile_dir, self._open_own_cdp)
        self._keep: dict[str, asyncio.Task[None]] = {}
        self._held: set[str] = set()
        self._handoff_keep_seconds = handoff_keep_seconds
        self._closed = False
        #: maxd's own ports: the browser tools never open a local page on them.
        self.engine_ports = config.engine_ports
        #: Who holds control of each run's live view. It lives here because the
        #: live route and the run's tools share this service, and a run's end
        #: reaches it through ``close_run``.
        self.owner_control = OwnerControl()

    @property
    def mode(self) -> BrowserMode:
        """The Chrome new browser work goes to: Max's own or the owner's."""
        return self._mode

    async def set_mode(self, mode: BrowserMode) -> BrowserMode:
        """Work in ``mode``'s Chrome from now on, and remember the choice.

        No restart: the pool holds one session per mode and makes the other
        on first use. Switching to the owner's Chrome always verifies the
        attach, even when owner mode is already chosen, so the owner
        clicks Allow now and a Chrome that cannot be attached to fails
        here, leaving the mode as it was. Leaving owner mode detaches
        from the owner's Chrome once no run uses it (at once, or at the
        last such run's end): Allow is per connection. Runs already at
        work keep the session (and tab) they started on.
        """
        async with self._lifecycle:
            if self._closed:
                raise BrowserServiceClosed("Max browser service is closed")
            if mode == MODE_OWNER:
                await self._pool.session_for(mode).start()
            if self._mode_store is not None:
                await asyncio.to_thread(self._mode_store.write, mode)
            self._mode = mode
            logger.info("browser_mode_switched", extra={"mode": mode})
            if mode != MODE_OWNER:
                await self._detach_owner_if_unused_locked()
            return self._mode

    def _owner_in_use(self) -> bool:
        """Whether a run still works in the owner's Chrome.

        A view bound to the owner session counts, tab or not: detaching
        under it would make its next call attach again mid-run. A held
        tab counts through its view, which stays until the hold ends.
        """
        owner = self._pool.peek(MODE_OWNER)
        if owner is None:
            return False
        return any(view.session is owner for view in self._views.values()) or any(
            owner.has_page(run_id) for run_id in self._keep
        )

    async def _detach_owner_if_unused(self) -> None:
        """Detach under the lifecycle lock, for a run that just ended.

        ``set_mode`` holds the lock while the owner session starts (up
        to the Allow wait) and only then records owner mode, so a run
        ending in that window must queue behind the switch instead of
        detaching the fresh session under it (task 554 round 2). No
        lifecycle holder calls back into a run's end, so this cannot
        deadlock; the ended run's tab is already closed by then.
        """
        async with self._lifecycle:
            await self._detach_owner_if_unused_locked()

    async def _detach_owner_if_unused_locked(self) -> None:
        """Detach from the owner's Chrome when leaving owner mode (task 554).

        The caller holds ``_lifecycle``. The session is dropped from
        the pool and closed, which in owner mode closes only Max's
        tabs (none, when unused) and detaches; the owner's Chrome
        stays open. The next switch to owner mode attaches afresh, so
        Chrome asks Allow again.
        """
        if self._mode == MODE_OWNER or self._owner_in_use():
            return
        owner = self._pool.drop(MODE_OWNER)
        if owner is not None:
            await owner.close()

    def actions(self, run_id: str) -> asyncio.Lock:
        """The lock for this run's page work.

        Each run has its own page, so each run has its own lock: a run in a
        long check (up to two minutes) does not hold another run's browser
        tools. Profile-level work (launch, close) stays on ``_lifecycle``.
        """
        lock = self._run_locks.get(run_id)
        if lock is None:
            lock = asyncio.Lock()
            self._run_locks[run_id] = lock
        return lock

    async def session(self) -> ChromeSession:
        """The session the live view follows, started.

        A session a run already has a tab in wins over the current mode,
        so the live view keeps showing that run across a mode switch
        without attaching to the other Chrome; with no run tab anywhere,
        the current mode's session starts.
        """
        async with self._lifecycle:
            if self._closed:
                raise BrowserServiceClosed("Max browser service is closed")
            for made in self._pool.made():
                if made.active_run() is not None:
                    await made.start()
                    return made
            session = self._pool.session_for(self._mode)
            await session.start()
            return session

    async def session_for(self, run_id: str) -> ChromeSession:
        """The session ``run_id``'s tab lives in, started (task 554).

        Every per-run call goes through here: a run keeps the session
        its view was made on across a mode switch, and only a new view
        takes the current mode. A run with no view yet gets one, bound
        to the current mode.
        """
        async with self._lifecycle:
            if self._closed:
                raise BrowserServiceClosed("Max browser service is closed")
            session = self.view(run_id).session
            await session.start()
            return session

    async def open_teach_tab(self) -> tuple[Page, CDPSession]:
        """A lesson tab in Max's own Chrome, whatever the browser mode.

        It isn't registered with any run or the live-browser selector.
        Lessons record in Max's managed Chrome only (task 554 merge with
        the teach feature): never a recorder in the owner's Chrome, and
        never a tab a detach from the owner's Chrome would strand.
        """
        async with self._lifecycle:
            if self._closed:
                raise BrowserServiceClosed("Max browser service is closed")
            session = self._pool.session_for(MODE_OWN)
            await session.start()
        return await session.new_teach_page()

    async def fill_secret(
        self,
        run_id: str,
        ref: str,
        expected: ElementRef,
        host: str,
        secret: str,
        expected_url: str,
        live: Callable[[], bool],
    ) -> FillSecretResult:
        """Fill a saved password into the field ``ref`` points at (task 310).

        The ref is resolved against the issuing snapshot, then one
        evaluate in the element's own frame asserts the frame, the
        top-level host and the field before setting the value.
        ``expected_url`` is the URL the gate judged; a page that
        moved on is refused as changed. ``live`` is required: a
        missing check must never silently skip the re-check. One
        check function — owner control, then the gate's ``live`` —
        runs inside ``on_page`` before the field is resolved, and
        again immediately before the secret is sent, with no await
        in between, so a Stop, a policy change to Block or the owner
        taking control while the snapshot resolves still refuses
        the fill instead of filling it.
        """
        session = await self.session_for(run_id)

        def check() -> str | None:
            if self.owner_control.get(run_id).owners:
                return "owner_control"
            if not live():
                return "run_ended"
            return None

        async def _fill(page: Page) -> FillSecretResult:
            if refusal := check():
                return FillSecretResult(False, refusal, None)
            return await fill_secret_field(
                page,
                ref,
                {ref: expected},
                self._config.action_timeout_ms,
                host,
                secret,
                expected_url,
                check,
            )

        return await session.on_page(run_id, _fill)

    def view(self, run_id: str) -> BrowserView:
        """The calling run's own view; never another run's.

        A new run's view binds to the current mode's session; a run already
        at work keeps its session across a mode switch.
        """
        view = self._views.get(run_id)
        if view is None:
            view = BrowserView(self._pool.session_for(self._mode), run_id)
            self._views[run_id] = view
        return view

    @property
    def handoff_count(self) -> int:
        """How many ended runs still hold their tab open for the owner."""
        return len(self._keep)

    @property
    def extensions(self) -> ExtensionLoader:
        """The unpacked extensions of Max's own profile (task 560).

        Extensions live in Max's Chrome, never the owner's. Reading this
        makes no session, half-started or otherwise; loading through it
        starts Max's own Chrome. In owner mode the extension tools
        refuse instead (task 554).
        """
        return self._extensions

    async def _open_own_cdp(self) -> CDPSession:
        """The browser CDP session of Max's own Chrome, started on demand."""
        async with self._lifecycle:
            if self._closed:
                raise BrowserServiceClosed("Max browser service is closed")
            session = self._pool.session_for(MODE_OWN)
        return await session.browser_cdp()

    def has_tab(self, run_id: str) -> bool:
        """Whether this run still owns a tab, in either mode's session."""
        return any(session.has_page(run_id) for session in self._pool.made())

    def hold_for_owner(self, run_id: str) -> None:
        """Keep the run's tab after it ends: the owner has to finish something there.

        Set when a human check is left unfinished for the owner; the tab then
        outlives the run by ``handoff_keep_seconds``.
        """
        if not self._closed and run_id not in self._keep and self.has_tab(run_id):
            self._held.add(run_id)

    def release_hold(self, run_id: str) -> None:
        """The owner no longer needs the run's tab after it ends."""
        self._held.discard(run_id)

    async def close_run(self, run_id: str) -> None:
        """Close the run's tab at run end, or keep a held one for a bounded time.

        A held tab stays for ``handoff_keep_seconds`` and is closed when that
        time runs out, so the owner can finish what the run handed over.
        """
        self.owner_control.forget(run_id)
        if run_id in self._held and not self._closed:
            self._held.discard(run_id)
            previous = self._keep.pop(run_id, None)
            if previous is not None:
                previous.cancel()
            self._keep[run_id] = asyncio.create_task(self._expire(run_id))
            return
        self._forget_run(run_id)
        await self._close_pages(run_id)
        await self._detach_owner_if_unused()

    async def _close_pages(self, run_id: str) -> None:
        """Close the run's tab in whichever mode's session holds it."""
        for session in self._pool.made():
            await session.close_page(run_id)

    async def _expire(self, run_id: str) -> None:
        try:
            await asyncio.sleep(self._handoff_keep_seconds)
        except asyncio.CancelledError:
            return
        if self._keep.get(run_id) is not asyncio.current_task():
            return
        self._keep.pop(run_id, None)
        if self._closed:
            return
        self._forget_run(run_id)
        await self._close_pages(run_id)
        await self._detach_owner_if_unused()

    def _forget_run(self, run_id: str) -> None:
        self._views.pop(run_id, None)
        self._run_locks.pop(run_id, None)
        self._held.discard(run_id)
        keep = self._keep.pop(run_id, None)
        if keep is not None:
            keep.cancel()

    async def close(self) -> None:
        try:
            async with asyncio.timeout(CLOSE_TIMEOUT_SECONDS), self._lifecycle:
                self._closed = True
                for task in tuple(self._keep.values()):
                    task.cancel()
                self._keep.clear()
                self._held.clear()
                self._views.clear()
                self._run_locks.clear()
                await self._pool.close()
        except TimeoutError:
            self._closed = True
            logger.warning(
                "browser_service_close_timeout",
                extra={"timeout_seconds": CLOSE_TIMEOUT_SECONDS},
            )
