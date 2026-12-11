"""ChromeSession: one persistent Chrome profile, one page, serialized actions."""

import asyncio
import contextlib
from collections.abc import Callable, Sequence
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
    opened. Actions are serialized on one lock: one browser, one page.
    """

    def __init__(self, config: BrowserConfig) -> None:
        self._config = config
        self._lock = asyncio.Lock()
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._issued_refs: dict[str, ElementRef] = {}
        self._generation = 0
        self._crashed_page: Page | None = None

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
    def generation(self) -> int:
        return self._generation

    @property
    def has_live_page(self) -> bool:
        page = self._page
        if page is None or page is self._crashed_page or page.is_closed():
            return False
        browser = page.context.browser
        return browser is not None and browser.is_connected()

    async def start(self) -> None:
        async with self._lock:
            await self._ensure_page()

    async def _ensure_page(self) -> None:
        if self.has_live_page:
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
            page = context.pages[0] if context.pages else await context.new_page()
        except BaseException:
            await playwright.stop()
            raise
        page.on("crash", self._mark_crashed)
        self._playwright = playwright
        self._context = context
        self._page = page

    def _mark_crashed(self, page: Page) -> None:
        if page is self._page:
            self._crashed_page = page

    async def close(self) -> None:
        async with self._lock:
            await self._close()

    async def _close(self) -> None:
        context, playwright = self._context, self._playwright
        if self._page is not None:
            self._generation += 1
        self._context = None
        self._playwright = None
        self._page = None
        self._issued_refs = {}
        self._crashed_page = None
        try:
            if context is not None:
                await context.close()
        finally:
            if playwright is not None:
                await playwright.stop()

    async def navigate(self, url: str) -> str:
        """Go to ``url``, settle, and return the final URL."""
        async with self._lock:
            page = self._require_page()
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
            self._issued_refs = {}
            await wait_dom_quiet(
                page, SETTLE_QUIET_MS, SETTLE_MAX_MS, self._config.action_timeout_ms
            )
            return page.url

    async def snapshot(self) -> RawSnapshot:
        """The raw AI aria snapshot, with viewport size and scroll offset."""
        async with self._lock:
            page = self._require_page()
            text = await page.aria_snapshot(
                mode="ai", boxes=True, timeout=self._config.action_timeout_ms
            )
            view = cast(_PageView, await page.evaluate(_VIEWPORT_SCRIPT))
            self._issued_refs = parse_snapshot_refs(text)
            return RawSnapshot(
                text=text,
                url=page.url,
                title=view["title"],
                viewport_width=view["width"],
                viewport_height=view["height"],
                scroll_x=view["scrollX"],
                scroll_y=view["scrollY"],
            )

    async def act(self, steps: Sequence[Step]) -> ActResult:
        """Run up to 10 steps against the refs of the latest snapshot."""
        return await self.act_checked(steps, None, None)

    async def current_url(self) -> str:
        async with self._lock:
            return self._require_page().url

    async def plan(self, step: Step, ref: ElementRef | None) -> ActionIdentity:
        async with self._lock:
            return await plan_identity(
                self._require_page(), step, ref, self._config.action_timeout_ms
            )

    async def act_checked(
        self,
        steps: Sequence[Step],
        approved: Sequence[ActionIdentity] | None,
        live: Sequence[Callable[[], bool] | None] | None,
    ) -> ActResult:
        validate_steps(steps)
        async with self._lock:
            page = self._require_page()
            return await run_steps(
                page, steps, self._issued_refs, self._config.action_timeout_ms, approved, live
            )

    async def probe_checks(self) -> Reading:
        """The human checks in front of the current page, for the gate to weigh."""
        async with self._lock:
            return await find_checks(self._require_page())

    async def check(
        self,
        timeout_s: float,
        authorized: tuple[str, str] | None,
        live: Callable[[], bool] | None,
    ) -> CheckOutcome:
        """Find the human check in front of the page and press it like a person.

        This does not take the session lock for the loop: a check can wait on
        the page for the whole timeout, and the live view must keep reading
        while it does. The caller serializes tool calls on
        ``BrowserService.actions`` instead, and ``live`` is re-checked before
        every press.
        """
        return await pass_human_check(self._require_page(), timeout_s, authorized, live)

    async def new_cdp_session(self) -> CDPSession:
        """A CDP session on the shared page, for screencast and other CDP-only
        surfaces. The caller owns it and must detach it."""
        async with self._lock:
            await self._ensure_page()
            context = self._context
            assert context is not None
            return await context.new_cdp_session(self._require_page())

    def _require_page(self) -> Page:
        page = self._page
        if page is None or not self.has_live_page:
            raise BrowserDriverError("the browser page is closed or has not started")
        return page
