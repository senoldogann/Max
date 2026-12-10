"""One browser session for Max tools and the live view."""

import asyncio

from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.view import BrowserView


class BrowserService:
    def __init__(self, config: BrowserConfig) -> None:
        self.actions = asyncio.Lock()
        self._lifecycle = asyncio.Lock()
        self._session = ChromeSession(config)
        self._view = BrowserView(self._session)
        self._closed = False

    async def session(self) -> ChromeSession:
        async with self._lifecycle:
            if self._closed:
                raise RuntimeError("Max browser service is closed")
            await self._session.start()
            return self._session

    def view(self) -> BrowserView:
        return self._view

    async def close(self) -> None:
        async with self.actions, self._lifecycle:
            self._closed = True
            await self._session.close()
