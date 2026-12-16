"""Max's Chrome for the tools and the live view, one tab per run.

Several profiles, one in use (task 556): the choice persists in the data
directory, switching closes the current Chrome and the next browser work
starts on the chosen profile, whose own user data directory carries its
own profile lock.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Callable
from dataclasses import replace
from pathlib import Path
from time import monotonic

from playwright.async_api import CDPSession, Page

from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.driver.extensions import ExtensionLoader
from maxd.browser.driver.fill_secret import (
    FillSecretResult,
    card_field_facts,
    field_autocomplete,
    fill_secret_field,
)
from maxd.browser.driver.types import ElementRef
from maxd.browser.profile.errors import BrowserInUseError, BrowserLessonOpenError
from maxd.browser.profile.holder import refuse_launch_over_held_profile
from maxd.browser.profiles import INCOGNITO_PROFILE, ProfileStore, ProfileView
from maxd.browser.view import BrowserView
from maxd.desktop.escape_stop import EscapeStop
from maxd.erase_gate import EraseGate
from maxd.live.handoff import OwnerControl
from maxd.safari.desk import SafariDesk

logger = logging.getLogger(__name__)

#: How long the page of a run that ended while the owner still has to act
#: on it (a human check handed over) stays open.
HANDOFF_KEEP_SECONDS = 600.0

#: Whole-service shutdown budget (task 198). Runs are cancelled before this
#: in the lifespan, so no run should still hold its actions lock; close does
#: not wait for them, and the bound only guards against a wedged session
#: close holding exit open.
CLOSE_TIMEOUT_SECONDS = 7.0

#: The refusal while a run is using the browser, shared by the profile
#: work and the profile switch: neither closes Chrome under a run.
_BROWSER_IN_USE = "Max is using the browser for a task; stop it or wait, then try again"


class BrowserServiceClosed(RuntimeError):
    """The browser service has already shut down."""


class BrowserErasing(BrowserServiceClosed):
    """The owner's erase runs: Chrome is not launched on the profile about to go."""

    code = "browser_erasing"


class BrowserService:
    def __init__(
        self,
        config: BrowserConfig,
        session: ChromeSession | None,
        handoff_keep_seconds: float,
    ) -> None:
        self._lifecycle = asyncio.Lock()
        self._run_locks: dict[str, asyncio.Lock] = {}
        self._config = config
        data_dir = config.data_dir if config.data_dir is not None else config.profile_dir.parent
        self._profiles = ProfileStore(data_dir, config.profile_dir)
        if session is None:
            config = self._config_for(self._profiles.in_use())
            self._config = config
        self._session = session if session is not None else ChromeSession(config)
        self._views: dict[str, BrowserView] = {}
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
        self.escape_stop = EscapeStop(monotonic)
        #: Each run's tab in the owner's Safari (task 634). It lives here for
        #: the same reason: a run's end forgets its tab through ``close_run``.
        self.safari = SafariDesk()
        #: Shared with the run launcher; up while the owner's erase runs.
        self.erase_gate = EraseGate()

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

    @property
    def profile_dir(self) -> Path:
        """Max's Chrome user data directory."""
        return self._config.profile_dir

    async def session(self) -> ChromeSession:
        async with self._lifecycle:
            if self._closed:
                raise BrowserServiceClosed("Max browser service is closed")
            if self.erase_gate.up:
                # No action or lesson relaunches Chrome on the old profile
                # while the erase removes it (recheck-386-r2, fix 1).
                raise BrowserErasing("Max is erasing its data")
            if not self._session.is_started:
                # A sign-in window may hold Max's profile (task 555).
                await asyncio.to_thread(refuse_launch_over_held_profile, self._config.profile_dir)
            await self._session.start()
            return self._session

    async def open_teach_tab(self) -> tuple[Page, CDPSession]:
        """A lesson tab isn't registered with any run or the live-browser selector."""
        session = await self.session()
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
        field_tokens: frozenset[str] | None = None,
        allow_processor_frame: bool = False,
        approved_frame_host: str | None = None,
        approved_amount: str | None = None,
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
        the fill instead of filling it. A card fill into a processor
        frame passes ``allow_processor_frame`` with the frame host the
        owner approved: any other frame refuses.
        """
        session = await self.session()

        def check() -> str | None:
            state = self.owner_control.get(run_id)
            if state.ended:
                return "run_ended"
            if state.owners:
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
                field_tokens,
                allow_processor_frame,
                approved_frame_host,
                approved_amount,
            )

        return await session.on_page(run_id, _fill)

    def _run_in_browser(self) -> bool:
        """Whether a run is using the browser right now.

        A run mid-action holds its actions lock (its first action may not
        have opened its tab yet); a run between actions, and a tab held for
        the owner after its run ended, still own a live tab.
        """
        return any(lock.locked() for lock in self._run_locks.values()) or (
            self._session.active_run() is not None
        )

    @contextlib.asynccontextmanager
    async def profile_work(self, lesson_open: Callable[[], bool]) -> AsyncGenerator[None]:
        """Close the idle runs' session for work on the profile itself.

        Importing the owner's sign-ins and opening a sign-in window
        need the profile free: Chrome holds it while it runs. While a
        run is using the browser this refuses with
        :class:`BrowserInUseError` and closes nothing — a run must
        never lose its page under it. An idle session is closed, held
        tabs are dropped, and ``session()`` waits on the lifecycle
        lock until the work is done; the next browser action
        relaunches Chrome on the profile as the work left it.
        While ``lesson_open`` says a browser lesson's tab is open it
        refuses with :class:`BrowserLessonOpenError` the same way.
        ``lesson_open`` is required, with no default: a caller that
        forgets it must fail loudly, not silently skip the lesson check
        (task 555, PR #418 follow-up).
        """
        async with self._lifecycle:
            if self._closed:
                raise BrowserServiceClosed("Max browser service is closed")
            if self.erase_gate.up:
                # No import or sign-in window writes or opens the profile
                # the erase is removing (PR #418 review).
                raise BrowserErasing("Max is erasing its data; try again when it is done")
            if self._run_in_browser():
                raise BrowserInUseError(_BROWSER_IN_USE)
            if lesson_open():
                raise BrowserLessonOpenError(
                    "a browser lesson is open; finish or discard it, then try again"
                )
            self._forget_tabs()
            await self._session.close()
            yield

    def _config_for(self, name: str) -> BrowserConfig:
        """The launch config for profile ``name``: its own directory (and
        so its own profile lock), its zoom, Incognito's emptying."""
        return replace(
            self._config,
            profile_dir=self._profiles.profile_dir(name),
            zoom_percent=self._profiles.zoom_percent(name),
            incognito=name == INCOGNITO_PROFILE,
        )

    async def profiles(self) -> tuple[ProfileView, ...]:
        """Default, Incognito and the added profiles, one in use."""
        return await asyncio.to_thread(self._profiles.list_profiles)

    async def add_profile(self, name: str) -> tuple[ProfileView, ...]:
        return await asyncio.to_thread(self._profiles.add, name)

    async def delete_profile(self, name: str) -> tuple[ProfileView, ...]:
        async with self._lifecycle:
            return await asyncio.to_thread(self._profiles.delete, name)

    async def set_profile_zoom(self, name: str, percent: int) -> tuple[ProfileView, ...]:
        """Set a profile's zoom; it draws at it from its next start, so a
        Chrome already running on it is left as it is."""
        async with self._lifecycle:
            views = await asyncio.to_thread(self._profiles.set_zoom, name, percent)
            if name == self._profiles.in_use():
                self._config = replace(self._config, zoom_percent=percent)
            return views

    async def set_profile(self, name: str) -> tuple[ProfileView, ...]:
        """Switch the profile in use: the current Chrome closes (its tabs
        with it) and the next browser work starts on ``name``. The choice
        persists, so a restart comes back on the same profile. While a
        run is using the browser this refuses with
        :class:`BrowserInUseError` and closes and persists nothing — a
        run must never lose its page under it, as in ``profile_work``."""
        async with self._lifecycle:
            if self._closed:
                raise BrowserServiceClosed("Max browser service is closed")
            await asyncio.to_thread(self._profiles.known, name)
            if self._run_in_browser():
                raise BrowserInUseError(_BROWSER_IN_USE)
            views = await asyncio.to_thread(self._profiles.select, name)
            self._forget_tabs()
            await self._session.close()
            self._config = self._config_for(name)
            self._session = ChromeSession(self._config)
            return views

    async def field_autocomplete(self, run_id: str, ref: str, expected: ElementRef) -> str | None:
        """The field's autocomplete attribute, read before any secret (task 376)."""
        session = await self.session()

        async def _read(page: Page) -> str | None:
            return await field_autocomplete(
                page, ref, {ref: expected}, self._config.action_timeout_ms
            )

        return await session.on_page(run_id, _read)

    async def card_field_facts(
        self, run_id: str, ref: str, expected: ElementRef
    ) -> tuple[str | None, str | None]:
        """A card field's frame host and amount as shown, before the gate (311)."""
        session = await self.session()

        async def _read(page: Page) -> tuple[str | None, str | None]:
            return await card_field_facts(
                page, ref, {ref: expected}, self._config.action_timeout_ms
            )

        return await session.on_page(run_id, _read)

    def view(self, run_id: str, redact: Callable[[str], str]) -> BrowserView:
        """The calling run's own view; never another run's. ``redact`` is the
        run's secret redaction, applied before the view clips page text."""
        view = self._views.get(run_id)
        if view is None:
            view = BrowserView(self._session, run_id, redact)
            self._views[run_id] = view
        return view

    @property
    def handoff_count(self) -> int:
        """How many ended runs still hold their tab open for the owner."""
        return len(self._keep)

    @property
    def extensions(self) -> ExtensionLoader:
        """The unpacked extensions of Max's profile (task 560)."""
        return self._session.extensions

    def has_tab(self, run_id: str) -> bool:
        """Whether this run still owns a tab."""
        return self._session.has_page(run_id)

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
        self.safari.forget(run_id)
        # A held tab stays open for the owner with no sign that Max drove it.
        await self._session.hide_cursor(run_id)
        if run_id in self._held and not self._closed:
            self._held.discard(run_id)
            previous = self._keep.pop(run_id, None)
            if previous is not None:
                previous.cancel()
            self._keep[run_id] = asyncio.create_task(self._expire(run_id))
            return
        self._forget_run(run_id)
        await self._session.close_page(run_id)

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
        await self._session.close_page(run_id)

    def _forget_tabs(self) -> None:
        """Drop every held tab's timer, every hold and every run's view."""
        for task in tuple(self._keep.values()):
            task.cancel()
        self._keep.clear()
        self._held.clear()
        self._views.clear()

    def _forget_run(self, run_id: str) -> None:
        self._views.pop(run_id, None)
        self._run_locks.pop(run_id, None)
        self._held.discard(run_id)
        keep = self._keep.pop(run_id, None)
        if keep is not None:
            keep.cancel()

    async def reset(self) -> bool:
        """Close Chrome and forget every tab, held ones included, but stay usable:
        the next browser action launches Chrome again on the profile then on disk
        (the owner erase removes the profile only after this, review-386 finding 4).

        Returns False when the close did not prove Chrome closed —
        its own bound, or a handle that timed out or failed inside
        it — so the erase names the profile as not cleanly removed
        (recheck-386-r2, F2; task 724, finding 1)."""
        try:
            async with asyncio.timeout(CLOSE_TIMEOUT_SECONDS), self._lifecycle:
                for run_id in (*self._views, *self._keep, *self._held):
                    self._forget_run(run_id)
                closed = await self._session.close()
        except TimeoutError:
            logger.warning(
                "browser_reset_timeout", extra={"timeout_seconds": CLOSE_TIMEOUT_SECONDS}
            )
            return False
        if not closed:
            logger.warning("browser_reset_incomplete")
        return closed

    async def close(self) -> None:
        # Wake tool calls waiting out an owner hold (task 597) first:
        # shutdown must not leave them parked on a hold nobody hands back.
        self.owner_control.close()
        try:
            async with asyncio.timeout(CLOSE_TIMEOUT_SECONDS), self._lifecycle:
                self._closed = True
                self._forget_tabs()
                self._run_locks.clear()
                if not await self._session.close():
                    logger.warning("browser_service_close_incomplete")
        except TimeoutError:
            self._closed = True
            logger.warning(
                "browser_service_close_timeout",
                extra={"timeout_seconds": CLOSE_TIMEOUT_SECONDS},
            )
