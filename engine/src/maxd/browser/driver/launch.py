"""Launch Max's Chrome, or attach to the owner's: the calls ChromeSession makes."""

import asyncio
from dataclasses import dataclass

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.browser.driver.attach import (
    INSPECT_PAGE,
    AttachError,
    endpoint_url,
    read_debug_endpoint,
    redact_endpoint,
)
from maxd.browser.driver.owner_tabs import OwnerTabGuard
from maxd.browser.driver.types import BrowserConfig
from maxd.browser.modes import MODE_OWNER


def ignored_default_args(channel: str | None) -> list[str]:
    """Playwright default switches Max's Chrome must not start with.

    ``--enable-automation`` would announce automation, so it is always
    dropped. Branded Chrome (``channel`` set) also drops Playwright's
    mock-keychain switches: with them, Chrome encrypts the profile's
    cookies with a public constant instead of the macOS
    ``Chrome Safe Storage`` Keychain key, so anyone who can read the
    profile directory can decrypt them, and cookies copied from the
    owner's Chrome (encrypted under the real key) cannot be read.
    The bundled Chromium (``channel`` is None, tests and CI) keeps them,
    so a test run never creates or reads an item in the login Keychain.
    """
    if channel is None:
        return ["--enable-automation"]
    return ["--enable-automation", "--use-mock-keychain", "--password-store=basic"]


async def launch_context(config: BrowserConfig) -> tuple[Playwright, BrowserContext]:
    """Start Playwright and Chrome on the profile; stop Playwright if Chrome fails to start.

    Downloads are accepted into Playwright's own temporary folder; the run's
    files adapter copies each one into the run's downloads folder.
    """
    playwright = await async_playwright().start()
    # Two explicit calls, so every argument stays typed: the
    # production launch, and the test launch that adds
    # --host-resolver-rules (tests only: map a named test host onto
    # a loopback port, so the fixture needs no privileged port;
    # production never sets host_resolver_rules).
    try:
        if config.host_resolver_rules is None:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(config.profile_dir),
                channel=config.channel,
                headless=config.headless,
                viewport={
                    "width": config.viewport_width,
                    "height": config.viewport_height,
                },
                accept_downloads=True,
                # Tests only: a local HTTPS fixture with a
                # self-signed certificate. Production never sets
                # ignore_https_errors.
                ignore_https_errors=config.ignore_https_errors,
                # Playwright adds --no-sandbox unless asked not to;
                # branded Chrome then shows its "unsupported flag"
                # banner. The bundled Chromium in CI keeps the
                # default so it starts in a container.
                chromium_sandbox=config.channel is not None,
                # Do not announce automation, and use the real
                # Keychain key instead of Playwright's mock keychain
                # (see ignored_default_args). No JS or user-agent
                # change.
                ignore_default_args=ignored_default_args(config.channel),
            )
        else:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(config.profile_dir),
                channel=config.channel,
                headless=config.headless,
                viewport={
                    "width": config.viewport_width,
                    "height": config.viewport_height,
                },
                accept_downloads=True,
                ignore_https_errors=config.ignore_https_errors,
                chromium_sandbox=config.channel is not None,
                ignore_default_args=ignored_default_args(config.channel),
                args=[f"--host-resolver-rules={config.host_resolver_rules}"],
            )
    except BaseException:
        await playwright.stop()
        raise
    return playwright, context


async def attach_context(config: BrowserConfig) -> tuple[Playwright, Browser, BrowserContext]:
    """Attach to the owner's already open Chrome over DevToolsActivePort.

    Ported from Dot's session attach at c72dfdb3e (task 554). Chrome asks
    the owner to click Allow; the connection waits ``attach_timeout_ms``
    for the answer. The returned context is the owner's own: its existing
    tabs are the owner's, never a run's (ChromeSession hands out no spare
    page in this mode), and closing means detaching, not closing Chrome.
    The endpoint path is a capability and is redacted from every error.
    """
    endpoint = await asyncio.to_thread(read_debug_endpoint, config.owner_data_dir)
    playwright = await async_playwright().start()
    try:
        browser = await playwright.chromium.connect_over_cdp(
            endpoint_url(endpoint),
            timeout=config.attach_timeout_ms,
            # Chrome runs on this Mac, and Playwright must not put its own
            # emulation or download handling on it.
            is_local=True,
            no_defaults=True,
        )
    except PlaywrightError as error:
        await playwright.stop()
        waited = (
            f" (no answer within {config.attach_timeout_ms // 1000} s)"
            if isinstance(error, PlaywrightTimeoutError)
            else ""
        )
        raise AttachError(
            "Chrome did not accept the connection"
            + waited
            + "; keep a Chrome window open, click Allow when Chrome asks, "
            + f"and check that remote debugging is on ({INSPECT_PAGE}): "
            + redact_endpoint(str(error))
        ) from error
    except BaseException:
        await playwright.stop()
        raise
    if not browser.contexts:
        await browser.close()
        await playwright.stop()
        raise AttachError("Chrome has no browser context to open tabs in")
    context = browser.contexts[0]
    # Before anything else: Max must never answer a dialog in the
    # owner's own tabs (task 554). The guard lives as long as the
    # context's page events do; nothing needs to keep a reference.
    OwnerTabGuard(context)
    return playwright, browser, context


@dataclass(frozen=True, slots=True)
class OpenedContext:
    """A started Chrome: its driver, context, and any spare page.

    ``browser`` is set only in owner mode, where closing it detaches.
    ``startup_page`` is the blank page Max's own Chrome opens by itself,
    handed to the first run; in owner mode it is always ``None``, because
    every existing tab is the owner's (task 554).
    """

    playwright: Playwright
    browser: Browser | None
    context: BrowserContext
    startup_page: Page | None


async def open_context(config: BrowserConfig) -> OpenedContext:
    """Start the Chrome ``config.mode`` names: launch own, attach to owner's."""
    if config.mode == MODE_OWNER:
        playwright, browser, context = await attach_context(config)
        return OpenedContext(playwright, browser, context, None)
    playwright, context = await launch_context(config)
    startup = context.pages[0] if context.pages else None
    return OpenedContext(playwright, None, context, startup)
