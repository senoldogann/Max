"""DOM settle: wait until the page stops mutating, capped.

Ported from Dot's driver: a MutationObserver restarts a quiet timer on every
mutation; the wait ends after ``quiet_ms`` without one, or at ``max_ms`` at
the latest. It never waits for network idle, which analytics defeat.
"""

from typing import cast

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

SETTLE_QUIET_MS = 60
SETTLE_MAX_MS = 350

# Resolves true once the DOM has been quiet for quietMs, false at maxMs.
_QUIET_SCRIPT = """([quietMs, maxMs]) => new Promise((resolve) => {
  let quietTimer = 0;
  const finish = (settled) => {
    observer.disconnect();
    clearTimeout(quietTimer);
    clearTimeout(hardTimer);
    resolve(settled);
  };
  const observer = new MutationObserver(() => {
    clearTimeout(quietTimer);
    quietTimer = setTimeout(() => finish(true), quietMs);
  });
  observer.observe(document, {
    subtree: true, childList: true, attributes: true, characterData: true,
  });
  quietTimer = setTimeout(() => finish(true), quietMs);
  const hardTimer = setTimeout(() => finish(false), maxMs);
})"""


async def wait_dom_quiet(page: Page, quiet_ms: int, max_ms: int, load_timeout_ms: int) -> bool:
    """Wait for a DOM quiet window; True when the page settled within the cap.

    A step that navigated can destroy the execution context mid-wait; that
    page gets one more wait after DOMContentLoaded. A page that still does
    not answer reports False instead of raising, because the step that set
    it off already happened.
    """
    try:
        return cast(bool, await page.evaluate(_QUIET_SCRIPT, [quiet_ms, max_ms]))
    except PlaywrightError:
        pass
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=load_timeout_ms)
        return cast(bool, await page.evaluate(_QUIET_SCRIPT, [quiet_ms, max_ms]))
    except PlaywrightError:
        return False


async def wait_opened(page: Page, load_timeout_ms: int, quiet_timeout_ms: int) -> bool:
    """Wait for a tab that just opened to load its first document, then settle.

    The step that opened the tab already happened, so a tab that does not
    load in time is read as it is, reported False, never raised.
    """
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=load_timeout_ms)
    except PlaywrightError:
        return False
    return await wait_dom_quiet(page, SETTLE_QUIET_MS, SETTLE_MAX_MS, quiet_timeout_ms)
