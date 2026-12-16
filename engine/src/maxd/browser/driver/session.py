"""ChromeSession: one persistent Chrome profile, one tab per run, serialized actions.

Two chats browsing at once each get their own tab from the same context, and
a run can only reach the tabs it owns (see ``RunPages``). No clipboard
access: text is one input event.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from types import TracebackType

from playwright.async_api import BrowserContext, CDPSession, ElementHandle, Page, Playwright
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.action_identity import ActionIdentity
from maxd.browser.driver.act import parse_snapshot_refs, run_steps, validate_steps
from maxd.browser.driver.check import pass_human_check
from maxd.browser.driver.check_logic import CheckOutcome, Reading
from maxd.browser.driver.check_scan import find_checks
from maxd.browser.driver.cursor import PageCursor
from maxd.browser.driver.extensions import ExtensionLoader
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.identity import plan_identity
from maxd.browser.driver.launch import launch_context
from maxd.browser.driver.link_reach import with_link_reach
from maxd.browser.driver.page_events import Notice, PageEvents
from maxd.browser.driver.pages import RunPages
from maxd.browser.driver.read import ApprovedRead, guard_read, read_snapshot
from maxd.browser.driver.run_tabs import RunTabs
from maxd.browser.driver.settle import SETTLE_MAX_MS, SETTLE_QUIET_MS, wait_dom_quiet, wait_opened
from maxd.browser.driver.shutdown import (
    DRIVER_STOP_TIMEOUT_SECONDS,
    bounded_step,
    close_context_and_driver,
)
from maxd.browser.driver.tab_ledger import TabLedger
from maxd.browser.driver.types import (
    ActResult,
    BrowserConfig,
    BrowserDriverError,
    DownloadStartedError,
    ElementRef,
    NavigationTimeoutError,
    RawSnapshot,
    Step,
)
from maxd.browser.failures import closed_page_result
from maxd.browser.profiles import ProfileError, empty_profile_folder, prepare_profile_folder
from maxd.browser.watch import TabWatch
from maxd.browser.watch.console import ConsoleEntry
from maxd.browser.watch.extract import extract_records, field_spec
from maxd.browser.watch.network import CallGoneError, Fetched, answer_text
from maxd.json_types import JsonValue
from maxd.local_network import is_engine_url
from maxd.teardown import finish_teardown, start_or_cleanup

_LOG = logging.getLogger(__name__)


class ChromeSession(RunTabs):
    """A Playwright persistent context on a given profile directory, driven
    over the pipe (no remote debugging port). A run's tabs open on its first
    browser action and close at its end."""

    def __init__(self, config: BrowserConfig) -> None:
        self._config = config
        self._lock = asyncio.Lock()
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._startup_page: Page | None = None  # handed to the first run; no blank tab
        self._crashed: list[Page] = []
        self._pages: RunPages[Page] = RunPages(self._is_dead)
        self._events = PageEvents(self._on_popup, self._pages)
        self._records = TabWatch()
        self._files = RunFiles(config, lambda run_id, text: self._events.note(run_id, text))
        self._issued_refs: dict[str, dict[str, ElementRef]] = {}
        self._ledger = TabLedger(config.profile_dir.parent)  # task 559
        self._extensions = ExtensionLoader(config.profile_dir, self._open_browser_cdp)
        self._browser_cdp: CDPSession | None = None
        #: Max's own pointer, one overlay per tab (task 608).
        self._cursor = PageCursor()

    @property
    def extensions(self) -> ExtensionLoader:
        """The extensions of this profile (task 560)."""
        return self._extensions

    async def __aenter__(self) -> "ChromeSession":
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()

    @property
    def is_started(self) -> bool:
        """Whether Chrome is up on the profile right now."""
        return self._context is not None and self._browser_up()

    def generation(self, run_id: str) -> int:
        """How often this run's page was created or closed."""
        return self._pages.generation(run_id)

    def has_page(self, run_id: str) -> bool:
        """Whether this run owns a page that is still usable."""
        page = self._pages.get(run_id)
        return page is not None and self._connected(page)

    def active_run(self) -> str | None:
        """The run whose page the live view follows by default."""
        for run_id in reversed(self._pages.runs()):
            page = self._pages.get(run_id)
            if page is not None and self._connected(page):
                return run_id
        return None

    @property
    def engine_ports(self) -> frozenset[int]:
        """maxd's own ports, which the browser never opens on a local host."""
        return self._config.engine_ports

    @property
    def files(self) -> RunFiles:
        """The runs' downloads, file choosers and screenshot files."""
        return self._files

    def notices(self, run_id: str) -> tuple[Notice, ...]:
        """What the run's tabs did on their own since its last view (dialogs, new tabs)."""
        return self._events.take(run_id)

    def page_of(self, run_id: str) -> Page | None:
        """The run's page, for callers that may look but not act."""
        return self._pages.get(run_id)

    def live_page(self, run_id: str | None) -> Page | None:
        """The run's current tab for the live view (``None``: the newest run); never opens one."""
        target = run_id if run_id is not None else self.active_run()
        if target is None:
            return None
        return self._current(target)

    async def start(self) -> None:
        """Start Chrome and its profile; pages wait for the first action."""
        async with self._lock:
            await self._ensure_context()

    async def _ensure_context(self) -> None:
        if self._context is not None and self._browser_up():
            return
        await self._close()
        # Empty Incognito and write the zoom before Chrome starts on
        # the profile in use (task 556).
        await asyncio.to_thread(self._prepare_profile)
        playwright, context = await launch_context(self._config)
        # Provisional ownership first, before any await (task 724,
        # finding 2): from here a cancellation or a startup failure
        # closes both handles instead of losing them, so a later
        # close() is never the only thing that could have.
        self._playwright = playwright
        self._context = context
        startup = next((page for page in context.pages if not page.is_closed()), None)
        self._startup_page = startup
        if startup is not None:
            startup.on("crash", self._mark_crashed)
        try:
            await self._ledger.close_left(context)
            # Approved extensions load again at each start; a failure is logged (task 560).
            try:
                await self._extensions.reload_at_start()
            except BrowserDriverError as error:
                _LOG.warning("browser_extensions_start_failed", extra={"error": str(error)})
        except BaseException:
            await self._close()
            raise

    async def close(self) -> bool:
        """Close Chrome; whether both handles are proven closed."""
        async with self._lock:
            return await self._close()

    async def _close(self) -> bool:
        context, playwright = self._context, self._playwright
        self._pages.clear()
        self._startup_page = None
        self._context = None
        self._playwright = None
        self._issued_refs = {}
        self._crashed = []
        cdp, self._browser_cdp = self._browser_cdp, None
        self._events = PageEvents(self._on_popup, self._pages)
        self._records.clear()
        # Every step finishes even if the caller is cancelled: the
        # references above are already gone, so nothing could retry
        # a skipped driver stop.
        return await finish_teardown(self._close_steps(context, playwright, cdp))

    async def _close_steps(
        self,
        context: BrowserContext | None,
        playwright: Playwright | None,
        cdp: CDPSession | None,
    ) -> bool:
        # A clean end leaves no ledger entry, and a failed forget
        # never skips the closes after it. The forget is a local
        # file write with no peer to wedge, so it keeps main's
        # unbounded wait; bounding it would abandon the write
        # mid-flight to race a later record.
        try:
            await self._ledger.forget()
        except Exception as error:
            _LOG.warning("browser_ledger_forget_failed", extra={"error": str(error)})
        await self._files.clear()
        await self._cursor.clear()
        closed = await close_context_and_driver(context, playwright, cdp)
        if context is not None and self._config.incognito:
            # Incognito keeps nothing: what that Chrome kept goes (task 556).
            await asyncio.to_thread(empty_profile_folder, self._config.profile_dir)
        return closed

    def _prepare_profile(self) -> None:
        """Empty Incognito and write the zoom before Chrome starts (task 556)."""
        try:
            prepare_profile_folder(
                self._config.profile_dir, self._config.zoom_percent, self._config.incognito
            )
        except ProfileError as error:
            raise BrowserDriverError(str(error)) from error

    async def _open_browser_cdp(self) -> CDPSession:
        """The browser CDP session for ``Extensions``, made once; never locks (start holds it)."""
        if self._browser_cdp is not None:
            return self._browser_cdp
        browser = self._context.browser if self._context is not None else None
        if browser is None:
            raise BrowserDriverError("the browser is closed or has not started")
        self._browser_cdp = await start_or_cleanup(
            browser.new_browser_cdp_session(),
            lambda cdp: bounded_step(
                "browser_cdp_detach", cdp.detach(), DRIVER_STOP_TIMEOUT_SECONDS
            ),
        )
        return self._browser_cdp

    async def _page_for(self, run_id: str) -> Page:
        """The run's own page; open it on the run's first browser action."""
        page = self._current(run_id)
        if page is not None:
            self._pages.touch(run_id)
            return page
        # Dead or disconnected tabs are forgotten with the refs read on them.
        await self._close_page(run_id)
        await self._ensure_context()
        page = await self._open_page()
        self._pages.record(run_id, page)
        page.on("crash", self._mark_crashed)
        self._watch(run_id, page)
        await self._events.track_opens(run_id, page)
        await self._files.track(run_id, page)
        await self._ledger.sync(self._context, self._pages.all_pages(), self._startup_page)
        return page

    async def navigate(self, run_id: str, url: str) -> str:
        """Go to ``url``, settle, and return the final URL."""
        if is_engine_url(url, self._config.engine_ports):
            raise BrowserDriverError("Max does not open its own engine's pages")
        async with self._lock:
            page = await self._page_for(run_id)
            try:
                await page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=self._config.navigation_timeout_ms,
                )
            except PlaywrightTimeoutError as error:
                raise NavigationTimeoutError(
                    f"navigation to {url} did not finish within "
                    f"{self._config.navigation_timeout_ms} ms"
                ) from error
            except PlaywrightError as error:
                if "Download is starting" in str(error):
                    raise DownloadStartedError(f"{url} started a download") from error
                raise BrowserDriverError(f"navigation to {url} failed: {error}") from error
            self._issued_refs[run_id] = {}
            await wait_dom_quiet(
                page, SETTLE_QUIET_MS, SETTLE_MAX_MS, self._config.action_timeout_ms
            )
            return page.url

    async def snapshot(self, run_id: str) -> RawSnapshot:
        async with self._lock:
            snapshot = await self._snapshot(run_id, await self._page_for(run_id))
            self._issued_refs[run_id] = parse_snapshot_refs(snapshot.text)
            return snapshot

    async def approved_snapshot(
        self, run_id: str, approved: ApprovedRead, links: bool = False
    ) -> RawSnapshot:
        """The snapshot of the approved page; ``links`` adds where links can be reached."""
        async with self._lock:
            page = await self._page_for(run_id)
            async with guard_read(page, self._events, approved):
                snapshot = await self._snapshot(run_id, page)
                if links:
                    snapshot = await with_link_reach(page, snapshot)
            self._issued_refs[run_id] = parse_snapshot_refs(snapshot.text)
            return snapshot

    async def _snapshot(self, run_id: str, page: Page) -> RawSnapshot:
        if any(opened is page for opened in self._events.loading(run_id)):
            await wait_opened(
                page, self._config.navigation_timeout_ms, self._config.action_timeout_ms
            )
        return await read_snapshot(
            page, self._config.action_timeout_ms, await self._events.served_from(page)
        )

    async def approved_image(
        self, run_id: str, approved: ApprovedRead, capture: Callable[[Page], Awaitable[bytes]]
    ) -> bytes:
        async with self._lock:
            page = self._require_page(run_id)
            # The model's picture never shows Max's own pointer (task 608).
            async with guard_read(page, self._events, approved), self._cursor.hidden(page):
                return await capture(page)

    async def hide_cursor(self, run_id: str) -> None:
        """Take Max's pointer and badge out of the run's tab for good (task 608).

        A run that ended, a Stop and an owner take-over all land here; the
        tab may stay open (a human check kept for the owner) with no sign
        that Max is still driving it.
        """
        page = self._current(run_id)
        if page is not None:
            await self._cursor.hide(page)

    async def move_cursor_to(self, run_id: str, handle: ElementHandle, label: str) -> None:
        """Put Max's pointer on an element a tool is about to fill (task 608)."""
        page = self._current(run_id)
        if page is None:
            return
        try:
            box = await handle.bounding_box()
        except PlaywrightError:
            return
        if box is not None:
            await self._cursor.move(
                page,
                box["x"] + box["width"] / 2,
                box["y"] + box["height"] / 2,
                label,
            )

    async def act(self, run_id: str, steps: Sequence[Step]) -> ActResult:
        """Run up to 10 steps against the refs of the run's latest snapshot."""
        return await self.act_checked(run_id, steps, None, None, None)

    async def current_url(self, run_id: str) -> str:
        """The URL of the run's page; no live page is the closed result."""
        async with self._lock:
            if (page := self._current(run_id)) is None:
                raise closed_page_result()
            return page.url

    async def served_from(self, run_id: str) -> str | None:
        """The address the run's page was served from; it never opens a tab."""
        async with self._lock:
            page = self._require_page(run_id)
        return await self._events.served_from(page)

    async def plan(self, run_id: str, step: Step, ref: ElementRef | None) -> ActionIdentity:
        async with self._lock:
            return await plan_identity(
                await self._page_for(run_id), step, ref, self._config.action_timeout_ms
            )

    async def act_checked(
        self,
        run_id: str,
        steps: Sequence[Step],
        approved: Sequence[ActionIdentity] | None,
        live: Sequence[Callable[[], bool] | None] | None,
        commits: Sequence[bool] | None,
    ) -> ActResult:
        validate_steps(steps)
        async with self._lock:
            page = await self._page_for(run_id)
            async with self._events.acting(run_id, self._config.action_timeout_ms / 1000):
                result = await run_steps(
                    page,
                    steps,
                    self._issued_refs.get(run_id, {}),
                    self._config.action_timeout_ms,
                    approved,
                    live,
                    commits,
                    lambda allowed: self._events.allow_confirm(run_id, allowed),
                    self._cursor,
                )
            await self._ledger.sync(self._context, self._pages.all_pages(), self._startup_page)
            return result

    async def probe_checks(self, run_id: str) -> Reading:
        """The human checks in front of the run's page, for the gate to weigh."""
        async with self._lock:
            return await find_checks(self._require_page(run_id), set(), None)

    async def check(
        self,
        run_id: str,
        timeout_s: float,
        authorized: tuple[str, str] | None,
        live: Callable[[], bool] | None,
    ) -> CheckOutcome:
        """Keep the live view responsive while the check waits outside the session lock."""
        async with self._lock:
            page = self._require_page(run_id)
        # The check's cropped picture goes to the model: no pointer on it.
        async with self._cursor.hidden(page):
            return await pass_human_check(page, timeout_s, authorized, live)

    def console(self, run_id: str) -> tuple[ConsoleEntry, ...]:
        """The console lines and uncaught errors the run's tabs kept, oldest first."""
        return self._records.console(run_id)

    def calls(self, run_id: str) -> tuple[Fetched, ...]:
        """The XHR and fetch calls the run's tabs kept, oldest first."""
        return self._records.calls(run_id)

    def call(self, run_id: str, number: int) -> Fetched | None:
        """The kept call a number names, or ``None`` when it is no longer kept."""
        return self._records.call(run_id, number)

    async def answer(self, run_id: str, number: int, redact: Callable[[str], str]) -> str:
        """A kept call's answer, redacted before its cut, or the line saying it is gone."""
        call = self._records.call(run_id, number)
        if call is None:
            raise BrowserDriverError(
                f"no call #{number} is kept: read browser_network again for the numbers"
            )
        try:
            return await answer_text(call, redact)
        except CallGoneError as error:
            raise BrowserDriverError(str(error)) from error

    async def extract(
        self,
        run_id: str,
        records_spec: str,
        fields: dict[str, str],
        limit: int,
        approved: ApprovedRead,
    ) -> list[JsonValue]:
        """The records a CSS field spec reads from the run's page; it never opens a tab."""
        spec = field_spec(records_spec, fields, limit)
        if spec is None:
            raise BrowserDriverError(
                "the spec is not usable: give 1 to 20 fields of 'name': 'css selector' "
                "(an attribute as 'selector@attribute'), and a limit of 1 or more"
            )
        async with self._lock:
            page = self._require_page(run_id)
            try:
                async with guard_read(page, self._events, approved):
                    return await extract_records(page, spec)
            except ValueError as error:
                raise BrowserDriverError(str(error)) from error

    async def on_page[T](self, run_id: str, work: Callable[[Page], Awaitable[T]]) -> T:
        """Run ``work`` on the run's current tab under the session lock; never a new tab."""
        async with self._lock:
            return await work(self._require_page(run_id))

    async def new_cdp_session(self, run_id: str | None) -> CDPSession:
        """Attach to the selected or newest live tab. The caller owns and detaches CDP."""
        async with self._lock:
            target = run_id if run_id is not None else self.active_run()
            if target is None:
                raise BrowserDriverError("the browser page is closed or has not started")
            page = self._require_page(target)
            context = self._context
            if context is None:
                raise BrowserDriverError("the browser page is closed or has not started")
            return await context.new_cdp_session(page)
