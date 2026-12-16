"""Max's own pointer, drawn inside the run's page (task 608).

The pointer and the "Max bu sekmede calisiyor" badge are one overlay element
per tab, put in through CDP: ``Page.addScriptToEvaluateOnNewDocument`` for
every document a navigation opens, plus an evaluate in the current one. Its
markup lives in a closed shadow root, so the page's own scripts can neither
style nor read it, and the host is a random custom element name per session
with ``pointer-events: none`` and the top z-index, so it never takes a click
and never shifts layout or the accessibility tree.

The overlay is drawn from the driver, never from the page: state lives in the
CDP isolated world ``CURSOR_WORLD``, which page script cannot reach. A cursor
call is bounded and never fails an action: the pointer is decoration.

Look (task 607, ``max-assets/mockups/agent-cursor.html``): Max-blue arrow
#7FC0FF -> #2F6FDE -> #1E4FB8, white edge, soft halo, a slow sway, a label
"Max . <what it does>" and a ring on each click. ``prefers-reduced-motion``
turns the sway, the halo and the ring off.
"""

import asyncio
import logging
import secrets
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import cast

from playwright.async_api import CDPSession, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.cdp import cdp_on
from maxd.browser.driver.cursor_overlay import RIPPLE_SCRIPT, overlay_script
from maxd.json_types import JsonObject

_LOG = logging.getLogger(__name__)

#: The CDP isolated world the overlay's state lives in. Page script cannot
#: read a named isolated world, so what it holds stays Max's.
CURSOR_WORLD = "max-agent-cursor"
#: The world's state object, for the driver and for tests that read it back.
CURSOR_STATE = "__maxCursor"

#: One cursor call gets this long. It is decoration: a wedged page must
#: never hold an act step, and the action goes on when the draw times out.
CURSOR_TIMEOUT_S = 0.25


def _bounded(value: float) -> float:
    """A point the browser can draw: finite and inside a screen."""
    return min(max(value, -10000.0), 10000.0)


@dataclass(slots=True)
class _Layer:
    """One tab's overlay: its CDP session and the world's current context."""

    page: Page
    cdp: CDPSession
    frame_id: str
    host: str
    context_id: int | None = None
    at: tuple[float, float] | None = None
    label: str = ""
    #: The run wants the pointer and the badge on this page.
    visible: bool = True


class PageCursor:
    """Draws Max's pointer on the pages of one browser session.

    ``track_later`` attaches a new tab's overlay in the background; ``move``,
    ``ripple``, ``hide`` and ``hidden`` do its work under one short bound
    each. A page that went away or a CDP call that timed out never raises:
    the pointer is decoration and the action it announces goes on.
    """

    def __init__(self) -> None:
        self._layers: dict[Page, _Layer] = {}
        self._pending: dict[Page, asyncio.Task[None]] = {}
        #: Pages whose attach is still wanted; ``forget`` takes a page
        #: out, so a late attach step or callback is rejected instead
        #: of recreating the layer (task 724, finding 3).
        self._wanted: set[Page] = set()

    def track_later(self, page: Page) -> None:
        """Attach the overlay to ``page`` from a synchronous page handler."""
        if page in self._layers or page in self._pending:
            return
        self._wanted.add(page)
        task = asyncio.ensure_future(self._track(page))
        self._pending[page] = task
        task.add_done_callback(lambda done: self._pending.pop(page, None))

    async def _track(self, page: Page) -> None:
        if page in self._layers:
            return
        cdp: CDPSession | None = None
        try:
            cdp = await page.context.new_cdp_session(page)
            if page not in self._wanted:
                await self._detach(cdp)
                return
            await self._call(cdp, "Page.enable", {})
            await self._call(cdp, "Runtime.enable", {})
            tree = await self._call(cdp, "Page.getFrameTree", {})
            if page not in self._wanted:
                await self._detach(cdp)
                return
            layer = _Layer(page, cdp, _root_frame(tree), f"max-cursor-{secrets.token_hex(4)}")
            self._layers[page] = layer
            cdp_on(cdp, "Runtime.executionContextCreated", self._context_created(layer))

            def cleared(_event: JsonObject) -> None:
                if self._layers.get(page) is layer:
                    layer.context_id = None

            def loaded(_event: JsonObject) -> None:
                if self._layers.get(page) is layer:
                    _later(self._draw(layer))

            cdp_on(cdp, "Runtime.executionContextsCleared", cleared)
            await self._call(
                cdp,
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": overlay_script(layer.host, install=True), "worldName": CURSOR_WORLD},
            )
            cdp_on(cdp, "Page.loadEventFired", loaded)
            created = await self._call(
                cdp,
                "Page.createIsolatedWorld",
                {"frameId": layer.frame_id, "worldName": CURSOR_WORLD},
            )
            context_id = created.get("executionContextId")
            # A navigation between the attach and this answer makes the id
            # it names the old document's; the context event already set
            # the new one, so a later answer never overwrites it.
            if isinstance(context_id, int) and layer.context_id is None:
                layer.context_id = context_id
            await self._draw(layer)
        except asyncio.CancelledError:
            # ``forget`` cancelled the attach: no layer, no session left.
            if cdp is not None and self._layers.get(page) is None:
                await self._detach(cdp)
            raise
        except PlaywrightError as error:
            # The tab went away or never answered: no pointer on this page.
            _LOG.debug("browser_cursor_track_failed", extra={"error": str(error)})
        finally:
            if self._pending.get(page) is asyncio.current_task():
                self._wanted.discard(page)

    def _context_created(self, layer: _Layer) -> Callable[[JsonObject], None]:
        def created(event: JsonObject) -> None:
            if self._layers.get(layer.page) is not layer:
                return
            context = cast(JsonObject, event.get("context") or {})
            if context.get("name") != CURSOR_WORLD:
                return
            aux = cast(JsonObject, context.get("auxData") or {})
            if aux.get("frameId") != layer.frame_id:
                return
            context_id = context.get("id")
            if not isinstance(context_id, int):
                return
            layer.context_id = context_id
            # A navigation opened a new document: the pointer stays where
            # it last was, and the badge comes back with it.
            _later(self._draw(layer))

        return created

    async def _layer(self, page: Page) -> _Layer | None:
        """The page's overlay, waiting for a track that is still under way."""
        pending = self._pending.get(page)
        if pending is not None:
            try:
                await pending
            except PlaywrightError:
                pass
            except asyncio.CancelledError:
                # ``forget`` cancelled the attach, not this caller.
                task = asyncio.current_task()
                if task is not None and task.cancelling():
                    raise
        return self._layers.get(page)

    async def move(self, page: Page, x: float, y: float, label: str) -> None:
        """Put the pointer at a point in viewport CSS pixels, for ``label``."""
        layer = await self._layer(page)
        if layer is None:
            return
        layer.at = (_bounded(x), _bounded(y))
        layer.label = label
        layer.visible = True
        await self._draw(layer)

    async def ripple(self, page: Page) -> None:
        """Draw one click ring at the pointer."""
        layer = await self._layer(page)
        if layer is None or layer.context_id is None:
            return
        try:
            await self._evaluate(layer, RIPPLE_SCRIPT)
        except PlaywrightError:
            return

    async def hide(self, page: Page) -> None:
        """Take the pointer and the badge out of the page, and keep them out."""
        layer = await self._layer(page)
        if layer is None:
            return
        layer.visible = False
        await self._draw(layer)

    async def show(self, page: Page) -> None:
        """Bring the overlay back after :meth:`hide`; the next move redraws it."""
        layer = await self._layer(page)
        if layer is None:
            return
        layer.visible = True
        await self._draw(layer)

    @asynccontextmanager
    async def hidden(self, page: Page) -> AsyncGenerator[None]:
        """Hide the overlay while the model's picture is taken."""
        layer = await self._layer(page)
        if layer is None or not layer.visible:
            yield
            return
        layer.visible = False
        await self._draw(layer)
        try:
            yield
        finally:
            layer.visible = True
            await self._draw(layer)

    async def forget(self, page: Page) -> None:
        """The tab is gone: drop its overlay and its CDP session.

        An attach still under way is cancelled and rejected, so it
        cannot recreate the layer after the tab closed (task 724,
        finding 3)."""
        self._wanted.discard(page)
        pending = self._pending.pop(page, None)
        if pending is not None:
            pending.cancel()
        layer = self._layers.pop(page, None)
        if layer is not None:
            await self._detach(layer.cdp)

    async def clear(self) -> None:
        for page in tuple({*self._layers, *self._pending, *self._wanted}):
            await self.forget(page)

    @staticmethod
    async def _detach(cdp: CDPSession) -> None:
        try:
            async with asyncio.timeout(CURSOR_TIMEOUT_S):
                await cdp.detach()
        except (PlaywrightError, TimeoutError):
            return

    async def _draw(self, layer: _Layer) -> None:
        if layer.context_id is None or self._layers.get(layer.page) is not layer:
            return
        x, y = layer.at if layer.at is not None else (0.0, 0.0)
        script = overlay_script(
            layer.host,
            x,
            y,
            layer.label,
            visible=layer.visible and layer.at is not None,
            badge=layer.visible,
        )
        try:
            await self._evaluate(layer, script)
        except PlaywrightError as error:
            _LOG.debug("browser_cursor_draw_failed", extra={"error": str(error)})

    async def _evaluate(self, layer: _Layer, script: str) -> None:
        await self._call(
            layer.cdp,
            "Runtime.evaluate",
            {
                "expression": script,
                "contextId": layer.context_id,
                "returnByValue": True,
                "awaitPromise": False,
            },
        )

    @staticmethod
    async def _call(cdp: CDPSession, method: str, params: JsonObject) -> JsonObject:
        """One CDP call, bounded; a timeout is the page's silence, not a fault."""
        try:
            async with asyncio.timeout(CURSOR_TIMEOUT_S):
                return await cast(_Send, cdp.send)(method, params)
        except TimeoutError as error:
            raise PlaywrightError(f"the page did not answer {method}") from error


type _Send = Callable[[str, JsonObject], Awaitable[JsonObject]]


def _root_frame(tree: JsonObject) -> str:
    """The main frame's id from ``Page.getFrameTree``."""
    frame = cast(JsonObject, cast(JsonObject, tree.get("frameTree") or {}).get("frame") or {})
    frame_id = frame.get("id")
    if not isinstance(frame_id, str):
        raise PlaywrightError("the tab did not name its main frame")
    return frame_id


def _later(work: Awaitable[None]) -> None:
    """Do a draw from a synchronous CDP event handler."""
    asyncio.ensure_future(work).add_done_callback(_logged)


def _logged(task: asyncio.Task[None]) -> None:
    """Retrieve a background draw that failed, so it is logged once."""
    if not task.cancelled() and (error := task.exception()) is not None:
        _LOG.debug("browser_cursor_step_failed", extra={"error": str(error)})


__all__ = [
    "CURSOR_STATE",
    "CURSOR_TIMEOUT_S",
    "CURSOR_WORLD",
    "PageCursor",
    "overlay_script",
]
