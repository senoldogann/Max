"""The host of the page a run's browser tab shows, for tools that match a site."""

from urllib.parse import urlsplit

from maxd.agent.run_context import RunContext
from maxd.browser.driver import BrowserDriverError
from maxd.browser.service import BrowserService
from maxd.net.addresses import browser_host


class BrowserPageHost:
    def __init__(self, browser: BrowserService) -> None:
        self._browser = browser

    async def __call__(self, run: RunContext) -> str | None:
        """The run's page host, lowercased; ``None`` with no tab or no http page."""
        if not self._browser.has_tab(run.run_id):
            return None
        try:
            session = await self._browser.session()
            url = await session.current_url(run.run_id)
        except BrowserDriverError:
            return None
        split = urlsplit(url)
        if split.scheme not in ("http", "https") or not split.hostname:
            return None
        try:
            return browser_host(split.hostname)
        except (UnicodeError, ValueError):
            return None
