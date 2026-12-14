"""ChromeSession: one persistent Chrome profile, one tab per run, serialized actions.

Two chats browsing at once each get their own tab from the same context, and
a run can only reach the tabs it owns. A tab the run's own action opens
becomes its current tab (see ``RunPages``). Actions stay serialized on one
lock: one browser, one profile. No clipboard access: text is one input event.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from types import TracebackType

from playwright.async_api import BrowserContext, CDPSession, Page, Playwright
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.action_identity import ActionIdentity
from maxd.browser.driver.act import parse_snapshot_refs, run_steps, validate_steps
from maxd.browser.driver.check import pass_human_check
from maxd.browser.driver.check_logic import CheckOutcome, Reading
from maxd.browser.driver.check_scan import find_checks
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.identity import plan_identity
from maxd.browser.driver.launch import launch_context
from maxd.browser.driver.page_events import PageEvents, background_notice, fell_back_notice
from maxd.browser.driver.pages import RunPages
from maxd.browser.driver.read import close_pages, open_background_page, read_snapshot
from maxd.browser.driver.settle import SETTLE_MAX_MS, SETTLE_QUIET_MS, wait_dom_quiet, wait_opened
from maxd.browser.driver.shutdown import bounded_step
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
from maxd.browser.watch import TabWatch
from maxd.browser.watch.console import ConsoleEntry
from maxd.browser.watch.extract import extract_records, field_spec
from maxd.browser.watch.network import CallGoneError, Fetched, answer_text
from maxd.json_types import JsonValue
from maxd.local_network import is_engine_url

#: Shutdown budget (task 198): context close and driver stop are each bounded,
#: so a wedged Chrome cannot hold maxd's exit hostage (clean close: 0.8-2.8 s).
CONTEXT_CLOSE_TIMEOUT_SECONDS = 5.0
DRIVER_STOP_TIMEOUT_SECONDS = 1.0


class ChromeSession:
    """A Playwright persistent context on a given profile directory.

    Playwright drives Chrome over the pipe, so no remote debugging port is
    opened. A run's tabs open on its first browser action and close at its end.
    """

    def __init__(self, config: BrowserConfig) -> None:
        self._config = config
        self._lock = asyncio.Lock()
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        # The page a persistent context opens by itself is handed to the
        # first run that needs one, so no blank ownerless tab is left.
        self._startup_page: Page | None = None
        self._crashed: list[Page] = []
        self._pages: RunPages[Page] = RunPages(self._is_dead)
        self._events = PageEvents(self._on_popup)
        self._records = TabWatch()
        self._files = RunFiles(config, lambda run_id, text: self._events.note(run_id, text))
        self._issued_refs: dict[str, dict[str, ElementRef]] = {}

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

    def notices(self, run_id: str) -> tuple[str, ...]:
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
        playwright, context = await launch_context(self._config)
        startup = context.pages[0] if context.pages else None
        self._playwright = playwright
        self._context = context
        self._startup_page = startup
        if startup is not None:
            startup.on("crash", self._mark_crashed)

    def _browser_up(self) -> bool:
        context = self._context
        if context is None:
            return False
        browser = context.browser
        return browser is not None and browser.is_connected()

    def _connected(self, page: Page) -> bool:
        if self._is_dead(page):
            return False
        browser = page.context.browser
        return browser is not None and browser.is_connected()

    def _is_dead(self, page: Page) -> bool:
        return page.is_closed() or any(page is item for item in self._crashed)

    def _mark_crashed(self, page: Page) -> None:
        self._crashed.append(page)

    def _on_popup(self, run_id: str, opener: Page, popup: Page) -> None:
        """A run's tab opened another: adopt it when the run's action did it."""
        if not self._pages.owns(run_id, opener):
            return
        popup.on("crash", self._mark_crashed)
        self._watch(run_id, popup)
        self._events.track_opens_later(run_id, popup)
        self._files.track_later(run_id, popup)
        if self._pages.get(run_id) is opener and self._events.claim_expected(run_id):
            self._pages.adopt(run_id, popup)
            self._issued_refs.pop(run_id, None)
            self._events.adopted(run_id, popup)
            return
        self._pages.keep(run_id, popup)
        self._events.note(run_id, background_notice(popup.url))

    async def close(self) -> None:
        async with self._lock:
            await self._close()

    async def _close(self) -> None:
        context, playwright = self._context, self._playwright
        self._pages.clear()
        self._startup_page = None
        self._context = None
        self._playwright = None
        self._issued_refs = {}
        self._crashed = []
        self._events = PageEvents(self._on_popup)
        self._records.clear()
        self._files.clear()
        # The context close takes every page with it, so no per-tab round trips.
        if context is not None:
            await bounded_step("context_close", context.close(), CONTEXT_CLOSE_TIMEOUT_SECONDS)
        if playwright is not None:
            await bounded_step("driver_stop", playwright.stop(), DRIVER_STOP_TIMEOUT_SECONDS)

    async def close_page(self, run_id: str) -> None:
        """Close the run's own tab, if it still has one."""
        async with self._lock:
            await self._close_page(run_id)

    async def _close_page(self, run_id: str) -> None:
        pages = self._pages.close(run_id)
        self._issued_refs.pop(run_id, None)
        self._events.forget(run_id, pages)
        self._records.forget(run_id)
        self._files.forget(run_id)
        await close_pages(pages)

    def _current(self, run_id: str) -> Page | None:
        """The run's current live tab; when an adopted tab closed, the one under it."""
        page = self._pages.get(run_id)
        if page is not None and self._connected(page):
            return page
        back = self._pages.fall_back(run_id)
        if back is None or not self._connected(back):
            return None
        self._issued_refs.pop(run_id, None)
        self._events.note(run_id, fell_back_notice(back.url))
        return back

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
        return page

    def _watch(self, run_id: str, page: Page) -> None:
        self._events.watch(run_id, page)
        self._records.watch(run_id, page)
        self._files.watch(run_id, page)

    async def _open_page(self) -> Page:
        startup, self._startup_page = self._startup_page, None
        if startup is not None and not self._is_dead(startup):
            return startup
        context = self._context
        assert context is not None
        return await open_background_page(context, self._config.action_timeout_ms)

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
        """The raw AI aria snapshot, with viewport size, scroll offset and server.

        A tab the run's action just opened is read once it has loaded.
        """
        async with self._lock:
            page = await self._page_for(run_id)
            if any(opened is page for opened in self._events.loading(run_id)):
                await wait_opened(
                    page, self._config.navigation_timeout_ms, self._config.action_timeout_ms
                )
            snapshot = await read_snapshot(
                page, self._config.action_timeout_ms, await self._events.served_from(page)
            )
            self._issued_refs[run_id] = parse_snapshot_refs(snapshot.text)
            return snapshot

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
        """Run gated steps; a tab one of them opens becomes the run's tab.

        ``commits`` marks the steps the gate passed as a commit: only those
        may have a ``confirm()`` they raise accepted (see ``PageEvents``).
        """
        validate_steps(steps)
        async with self._lock:
            page = await self._page_for(run_id)
            self._events.begin_act(run_id)
            try:
                result = await run_steps(
                    page,
                    steps,
                    self._issued_refs.get(run_id, {}),
                    self._config.action_timeout_ms,
                    approved,
                    live,
                    commits,
                    lambda allowed: self._events.allow_confirm(run_id, allowed),
                )
            finally:
                self._events.end_act(run_id)
            await self._events.wait_expected(run_id, self._config.action_timeout_ms / 1000)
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
        """Find the human check in front of the run's page and press it like a person.

        This does not take the session lock for the loop: a check can wait on
        the page for the whole timeout, and the live view must keep reading
        while it does. The caller serializes the run's tool calls on
        ``BrowserService.actions(run_id)`` instead, and ``live`` is re-checked
        before every press. It never opens a tab: a run without a page has no
        check.
        """
        async with self._lock:
            page = self._require_page(run_id)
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

    async def answer(self, run_id: str, number: int) -> str:
        """What a kept call's server answered, or the line that says why it is gone."""
        call = self._records.call(run_id, number)
        if call is None:
            raise BrowserDriverError(
                f"no call #{number} is kept: read browser_network again for the numbers"
            )
        try:
            return await answer_text(call)
        except CallGoneError as error:
            raise BrowserDriverError(str(error)) from error

    async def extract(
        self, run_id: str, records_spec: str, fields: dict[str, str], limit: int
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
                return await extract_records(page, spec)
            except ValueError as error:
                raise BrowserDriverError(str(error)) from error

    async def on_page[T](self, run_id: str, work: Callable[[Page], Awaitable[T]]) -> T:
        """Run ``work`` on the run's current tab under the session lock; never a new tab."""
        async with self._lock:
            return await work(self._require_page(run_id))

    async def new_cdp_session(self, run_id: str | None) -> CDPSession:
        """A CDP session on one run's page, for screencast and other CDP-only
        surfaces. The live view passes the run it follows; ``None`` follows
        the newest page. It never opens a tab. The caller owns and detaches it.
        """
        async with self._lock:
            target = run_id if run_id is not None else self.active_run()
            if target is None:
                raise BrowserDriverError("the browser page is closed or has not started")
            page = self._require_page(target)
            context = self._context
            if context is None:
                raise BrowserDriverError("the browser page is closed or has not started")
            return await context.new_cdp_session(page)

    def _require_page(self, run_id: str) -> Page:
        """The run's own live page, never another run's and never a new one."""
        page = self._current(run_id)
        if page is None:
            raise BrowserDriverError("the browser page is closed or has not started")
        return page
