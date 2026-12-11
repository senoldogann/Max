"""Launch Chrome on Max's persistent profile: the one launch call ChromeSession makes."""

from playwright.async_api import BrowserContext, Playwright, async_playwright

from maxd.browser.driver.types import BrowserConfig


async def launch_context(config: BrowserConfig) -> tuple[Playwright, BrowserContext]:
    """Start Playwright and Chrome on the profile; stop Playwright if Chrome fails to start.

    Downloads are accepted into Playwright's own temporary folder; the run's
    files adapter copies each one into the run's downloads folder.
    """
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
    except BaseException:
        await playwright.stop()
        raise
    return playwright, context
