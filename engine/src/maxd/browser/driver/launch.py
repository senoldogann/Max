"""Launch Chrome on Max's persistent profile: the one launch call ChromeSession makes."""

from playwright.async_api import BrowserContext, Playwright, async_playwright

from maxd.browser.driver.types import BrowserConfig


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
    Playwright's ``--disable-back-forward-cache`` default stays: a history
    move then always brings a response, so the page keeps a known server.
    A restored page would read as local anyway, because a document that
    commits without its response has no known server (review 523 r2).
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
