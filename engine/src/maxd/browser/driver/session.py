"""ChromeSession: one persistent Chrome profile, one page per run, serialized actions.

Two chats browsing at once each get their own tab from the same context, and
a run can only reach the tab it owns. Actions stay serialized on one lock:
one browser process, one Chrome profile.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from types import TracebackType
from typing import TypedDict, cast

from playwright.async_api import (
    BrowserContext,
    CDPSession,
    Page,
    Playwright,
    async_playwright,
)
from playwright.async_api import (
    Error as PlaywrightError,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)

from maxd.action_identity import ActionIdentity
from maxd.browser.driver.act import parse_snapshot_refs, run_steps, validate_steps
from maxd.browser.driver.check import pass_human_check
from maxd.browser.driver.check_logic import CheckOutcome, Reading
from maxd.browser.driver.check_scan import find_checks
from maxd.browser.driver.identity import plan_identity
from maxd.browser.driver.pages import RunPages
from maxd.browser.driver.settle import SETTLE_MAX_MS, SETTLE_QUIET_MS, wait_dom_quiet
from maxd.browser.driver.types import (
    ActResult,
    BrowserConfig,
    BrowserDriverError,
    ElementRef,
    NavigationTimeoutError,
    RawSnapshot,
    Step,
)

logger = logging.getLogger(__name__)

#: Shutdown budget (task 198): closing the context and stopping the driver
#: are each bounded, so a wedged Chrome cannot hold maxd's exit hostage.
#: Playwright's stop kills the browser process, so giving up on a slow
#: context close still leaves no Chrome holding the profile. A clean close
#: lets Chrome flush cookies and session state; headed Chrome with three
#: tabs and a screencast took 0.8-2.8 s on the owner's Mac, so the bound
#: leaves room for that and only cuts off a wedged browser.
CONTEXT_CLOSE_TIMEOUT_SECONDS = 5.0
DRIVER_STOP_TIMEOUT_SECONDS = 1.0


async def _bounded(step: str, work: Awaitable[None], timeout: float) -> None:
    """Run one shutdown step, giving up (loudly) after ``timeout`` seconds."""
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout):
            await work
    except TimeoutError:
        logger.warning(
            "browser_close_step_timeout",
            extra={"step": step, "timeout_seconds": timeout},
        )
    except PlaywrightError as error:
        # A crash already took the browser; there is nothing left to close.
        logger.debug(
            "browser_close_step_failed",
            extra={"step": step, "error": str(error)},
        )
    else:
        logger.debug(
            "browser_close_step_done",
            extra={
                "step": step,
                "duration_ms": round((time.monotonic() - started) * 1000, 3),
            },
        )


_VIEWPORT_SCRIPT = """() => ({
  width: window.innerWidth,
  height: window.innerHeight,
  scrollX: window.scrollX,
  scrollY: window.scrollY,
  title: document.title.slice(0, 400),
})"""


class _PageView(TypedDict):
    width: int
    height: int
    scrollX: int
    scrollY: int
    title: str


class ChromeSession:
    """A Playwright persistent context on a given profile directory.

    Playwright drives Chrome over the pipe, so no remote debugging port is
    opened. Every run owns one page; pages are opened on the run's first
    browser action and closed when the run ends.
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

    @property
    def has_live_page(self) -> bool:
        """Whether any run owns a live page."""
        return self.active_run() is not None

    def active_run(self) -> str | None:
        """The run whose page the live view follows by default."""
        for run_id in reversed(self._pages.runs()):
            page = self._pages.get(run_id)
            if page is not None and self._connected(page):
                return run_id
        return None

    def page_of(self, run_id: str) -> Page | None:
        """The run's page, for callers that may look but not act."""
        return self._pages.get(run_id)

    async def start(self) -> None:
        """Start Chrome and its profile; pages wait for the first action."""
        async with self._lock:
            await self._ensure_context()

    async def _ensure_context(self) -> None:
        if self._context is not None and self._browser_up():
            return
        await self._close()
        config = self._config
        playwright = await async_playwright().start()
        try:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(config.profile_dir),
                channel=config.channel,
                headless=config.headless,
                viewport={"width": config.viewport_width, "height": config.viewport_height},
                accept_downloads=True,
                # Playwright adds --no-sandbox unless asked not to; branded
                # Chrome then shows its "unsupported flag" banner. The bundled
                # Chromium in CI keeps the default so it starts in a container.
                chromium_sandbox=config.channel is not None,
                # Do not announce automation; this is the only launch change
                # for human checks (no JS, no user-agent change, no other flag).
                ignore_default_args=["--enable-automation"],
            )
            # Long text is pasted through the clipboard (see act._type_text).
            with contextlib.suppress(PlaywrightError):
                await context.grant_permissions(["clipboard-read", "clipboard-write"])
            startup = context.pages[0] if context.pages else None
        except BaseException:
            await playwright.stop()
            raise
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
        # Close the context directly: it closes every page with it, so the
        # old page-by-page loop only added a round trip per tab (and each
        # one could stall on a wedged renderer) before the real close.
        if context is not None:
            await _bounded("context_close", context.close(), CONTEXT_CLOSE_TIMEOUT_SECONDS)
        if playwright is not None:
            await _bounded("driver_stop", playwright.stop(), DRIVER_STOP_TIMEOUT_SECONDS)

    async def close_page(self, run_id: str) -> None:
        """Close the run's own tab, if it still has one."""
        async with self._lock:
            await self._close_page(run_id)

    async def _close_page(self, run_id: str) -> None:
        page = self._pages.close(run_id)
        self._issued_refs.pop(run_id, None)
        if page is not None and not page.is_closed():
            with contextlib.suppress(PlaywrightError):
                await page.close()

    async def _page_for(self, run_id: str) -> Page:
        """The run's own page; open it on the run's first browser action."""
        page = self._pages.get(run_id)
        if page is not None and self._connected(page):
            self._pages.touch(run_id)
            return page
        # A dead or disconnected page is forgotten with the refs read on it.
        self._pages.close(run_id)
        self._issued_refs.pop(run_id, None)
        await self._ensure_context()
        page = await self._open_page()
        self._pages.record(run_id, page)
        page.on("crash", self._mark_crashed)
        return page

    async def _open_page(self) -> Page:
        startup, self._startup_page = self._startup_page, None
        if startup is not None and not self._is_dead(startup):
            return startup
        context = self._context
        assert context is not None
        return await context.new_page()

    async def navigate(self, run_id: str, url: str) -> str:
        """Go to ``url``, settle, and return the final URL."""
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
                raise BrowserDriverError(f"navigation to {url} failed: {error}") from error
            self._issued_refs[run_id] = {}
            await wait_dom_quiet(
                page, SETTLE_QUIET_MS, SETTLE_MAX_MS, self._config.action_timeout_ms
            )
            return page.url

    async def snapshot(self, run_id: str) -> RawSnapshot:
        """The raw AI aria snapshot, with viewport size and scroll offset."""
        async with self._lock:
            page = await self._page_for(run_id)
            text = await page.aria_snapshot(
                mode="ai", boxes=True, timeout=self._config.action_timeout_ms
            )
            view = cast(_PageView, await page.evaluate(_VIEWPORT_SCRIPT))
            self._issued_refs[run_id] = parse_snapshot_refs(text)
            return RawSnapshot(
                text=text,
                url=page.url,
                title=view["title"],
                viewport_width=view["width"],
                viewport_height=view["height"],
                scroll_x=view["scrollX"],
                scroll_y=view["scrollY"],
            )

    async def act(self, run_id: str, steps: Sequence[Step]) -> ActResult:
        """Run up to 10 steps against the refs of the run's latest snapshot."""
        return await self.act_checked(run_id, steps, None, None)

    async def current_url(self, run_id: str) -> str:
        """The URL of the run's page; it never opens a tab or starts Chrome."""
        async with self._lock:
            return self._require_page(run_id).url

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
    ) -> ActResult:
        validate_steps(steps)
        async with self._lock:
            page = await self._page_for(run_id)
            return await run_steps(
                page,
                steps,
                self._issued_refs.get(run_id, {}),
                self._config.action_timeout_ms,
                approved,
                live,
            )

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
        page = self._pages.get(run_id)
        if page is None or not self._connected(page):
            raise BrowserDriverError("the browser page is closed or has not started")
        return page
