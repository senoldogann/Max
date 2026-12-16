"""Launch Chrome on Max's persistent profile: the one launch call ChromeSession makes."""

import asyncio

from playwright.async_api import BrowserContext, Playwright, async_playwright

from maxd.browser.driver.shutdown import DRIVER_STOP_TIMEOUT_SECONDS, bounded_step
from maxd.browser.driver.types import BrowserConfig
from maxd.browser.profile.keychain import (
    KeychainMode,
    parse_marker,
    playwright_defaults_to_drop,
    read_keychain_mode,
)
from maxd.browser.profile.preferences import (
    HIDE_CRASH_BUBBLE,
    keep_session_cookies,
    turn_off_chrome_saving,
)
from maxd.teardown import finish_teardown, start_or_cleanup


def ignored_default_args(channel: str | None, mode: KeychainMode | None = None) -> list[str]:
    """Playwright default switches Max's Chrome must not start with.

    ``--enable-automation`` would announce automation, so it is always
    dropped. The keychain switches follow the profile's marker
    (``mode``; inferred from ``channel`` when the profile has none):
    a ``system`` profile drops Playwright's mock-keychain switches —
    with them, Chrome encrypts the profile's cookies with a public
    constant instead of the macOS ``Chrome Safe Storage`` Keychain
    key, so anyone who can read the profile directory can decrypt
    them, and cookies copied from the owner's Chrome (encrypted under
    the real key) cannot be read. A ``mock`` profile keeps them, so
    the bundled Chromium in tests and CI never creates or reads an
    item in the login Keychain, and a profile written with the mock
    key stays readable.
    Playwright's ``--disable-back-forward-cache`` default stays: a history
    move then always brings a response, so the page keeps a known server.
    A restored page would read as local anyway, because a document that
    commits without its response has no known server (review 523 r2).
    """
    resolved = mode if mode is not None else parse_marker(None, channel)
    return ["--enable-automation", *playwright_defaults_to_drop(resolved)]


async def launch_context(config: BrowserConfig) -> tuple[Playwright, BrowserContext]:
    """Start Playwright and Chrome on the profile; stop Playwright if Chrome fails to start.

    The profile is always read with the keychain its marker records
    (inferred from the channel when it has none), so an imported or
    signed-in profile is never opened with the wrong key. Downloads
    are accepted into Playwright's own temporary folder; the run's
    files adapter copies each one into the run's downloads folder.
    """
    # The profile writes finish even when the caller is cancelled:
    # a thread left writing preferences would race the next launch.
    mode = await finish_teardown(
        asyncio.to_thread(read_keychain_mode, config.profile_dir, config.channel)
    )
    # Session cookies (imported or signed in) survive the start only
    # when the last run is said to have crashed (profile/preferences).
    await finish_teardown(asyncio.to_thread(keep_session_cookies, config.profile_dir, create=False))
    # Nothing the sign-in window may have saved is filled by Chrome itself.
    await finish_teardown(asyncio.to_thread(turn_off_chrome_saving, config.profile_dir))
    # Provisional ownership: a cancellation while the driver starts
    # still stops the driver it started (task 724, finding 2).
    playwright = await start_or_cleanup(
        async_playwright().start(),
        lambda started: bounded_step("driver_stop", started.stop(), DRIVER_STOP_TIMEOUT_SECONDS),
    )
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
                # Do not announce automation, and read the profile with
                # the keychain its marker records (see
                # ignored_default_args). No JS or user-agent change.
                ignore_default_args=ignored_default_args(config.channel, mode),
                args=[HIDE_CRASH_BUBBLE],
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
                ignore_default_args=ignored_default_args(config.channel, mode),
                args=[HIDE_CRASH_BUBBLE, f"--host-resolver-rules={config.host_resolver_rules}"],
            )
    except BaseException as error:
        # Shielded and bounded: a second cancellation must not skip
        # the stop and leave the driver (and its Chrome) behind.
        await finish_teardown(
            bounded_step("driver_stop", playwright.stop(), DRIVER_STOP_TIMEOUT_SECONDS),
            pending=error,
        )
        raise
    return playwright, context
