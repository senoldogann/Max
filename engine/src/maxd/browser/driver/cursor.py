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
import json
import logging
import secrets
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import cast

from playwright.async_api import CDPSession, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.cdp import cdp_on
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

#: The overlay itself. ``state.host`` is the random element name of this
#: session. With ``install`` set the script only fills an empty world, so the
#: install script and a redraw after navigation cannot fight each other.
_OVERLAY = r"""((state) => {
  if (window !== window.top) return null;
  if (state.install && globalThis.__maxCursorRoot) return globalThis.__maxCursor;
  if (!document.documentElement) return null;
  const box = globalThis.__maxCursor || (globalThis.__maxCursor = {
    x: -1, y: -1, label: "", badge: false, visible: false, clicks: 0
  });
  let root = globalThis.__maxCursorRoot || null;
  if (!state.visible && !state.badge) {
    if (root && root.host.isConnected) root.host.remove();
    else {
      const stale = document.documentElement.querySelector(state.host);
      if (stale) stale.remove();
    }
    globalThis.__maxCursorRoot = null;
    box.visible = false;
    box.badge = false;
    return box;
  }
  if (!root || !root.host.isConnected) root = globalThis.__maxCursorRoot = build(state);
  root.wrap.style.transform = "translate(" + state.x + "px, " + state.y + "px)";
  root.label.textContent = state.label;
  root.label.style.opacity = state.label ? "1" : "0";
  root.arrow.style.display = state.visible ? "block" : "none";
  root.halo.style.display = state.visible ? "block" : "none";
  root.badge.style.display = state.badge ? "block" : "none";
  box.host = state.host;
  box.x = state.x;
  box.y = state.y;
  box.label = state.label;
  box.badge = state.badge;
  box.visible = state.visible;
  return box;

  function build(state) {
    const host = document.createElement(state.host);
    host.setAttribute("aria-hidden", "true");
    host.setAttribute("role", "presentation");
    host.style.cssText =
      "all:initial;position:fixed;left:0;top:0;width:0;height:0;margin:0;" +
      "padding:0;border:0;overflow:visible;pointer-events:none;" +
      "z-index:2147483647";
    const shadow = host.attachShadow({mode: "closed"});
    shadow.innerHTML =
      "<style>" +
      ".wrap{position:absolute;left:0;top:0;transform-origin:0 0;" +
      "transition:transform .14s cubic-bezier(.2,.7,.3,1);pointer-events:none}" +
      ".halo{position:absolute;left:-9px;top:-9px;width:34px;height:34px;" +
      "border-radius:50%;pointer-events:none;background:radial-gradient(" +
      "circle,rgba(47,111,222,.38),rgba(47,111,222,0) 70%);" +
      "animation:max-halo 2.4s ease-in-out infinite}" +
      ".arrow{position:absolute;left:0;top:0;pointer-events:none;" +
      "filter:drop-shadow(0 2px 5px rgba(30,79,184,.45));" +
      "animation:max-sway 2.6s ease-in-out infinite}" +
      ".label{position:absolute;left:22px;top:18px;padding:3px 8px;" +
      "border-radius:7px;background:rgba(9,24,48,.92);color:#fff;" +
      "font:600 12px/1.4 -apple-system,system-ui,sans-serif;white-space:nowrap;" +
      "pointer-events:none;opacity:0;transition:opacity .12s ease-out;" +
      "box-shadow:0 2px 8px rgba(9,24,48,.35)}" +
      ".ring{position:absolute;left:-14px;top:-14px;width:28px;height:28px;" +
      "border-radius:50%;border:2px solid rgba(47,111,222,.85);opacity:0;" +
      "pointer-events:none}" +
      ".ring.on{animation:max-ring .38s ease-out}" +
      ".badge{position:fixed;top:12px;right:12px;padding:5px 10px;" +
      "border-radius:999px;background:#F4F8FF;color:#1E4FB8;" +
      "font:600 12px/1.4 -apple-system,system-ui,sans-serif;white-space:nowrap;" +
      "pointer-events:none;display:none;box-shadow:0 2px 10px rgba(31,79,184,.22)," +
      "0 0 0 1px rgba(47,111,222,.12)}" +
      "@keyframes max-sway{0%,100%{transform:rotate(-2deg)}50%{transform:rotate(2deg)}}" +
      "@keyframes max-halo{0%,100%{opacity:.55;transform:scale(.92)}" +
      "50%{opacity:1;transform:scale(1.1)}}" +
      "@keyframes max-ring{0%{opacity:.9;transform:scale(.35)}" +
      "100%{opacity:0;transform:scale(1.7)}}" +
      "@media (prefers-reduced-motion: reduce){.wrap,.arrow,.halo,.ring{" +
      "animation:none!important;transition:none!important}}" +
      "</style>" +
      '<div class="wrap">' +
      '<div class="halo"></div>' +
      '<svg class="arrow" width="20" height="26" viewBox="0 0 20 26">' +
      '<defs><linearGradient id="max-g" x1="0" y1="0" x2="1" y2="1">' +
      '<stop offset="0" stop-color="#7FC0FF"/>' +
      '<stop offset=".55" stop-color="#2F6FDE"/>' +
      '<stop offset="1" stop-color="#1E4FB8"/></linearGradient></defs>' +
      '<path d="M2 2 L2 21 L7 16 L11 24 L14.5 22 L10.5 14.5 L17 14 Z" ' +
      'fill="url(#max-g)" stroke="#fff" stroke-width="1.6" ' +
      'stroke-linejoin="round"/></svg>' +
      '<span class="label"></span><span class="ring"></span></div>' +
      '<div class="badge">Max bu sekmede \u00e7al\u0131\u015f\u0131yor</div>';
    document.documentElement.appendChild(host);
    const pick = (selector) => shadow.querySelector(selector);
    const ring = pick(".ring");
    const arrow = pick(".arrow");
    ring.addEventListener("animationend", () => ring.classList.remove("on"));
    globalThis.__maxCursorRipple = () => {
      ring.classList.remove("on");
      void ring.offsetWidth;
      ring.classList.add("on");
      globalThis.__maxCursor.clicks += 1;
    };
    globalThis.__maxCursorProbe = () => ({
      reduced: matchMedia("(prefers-reduced-motion: reduce)").matches,
      sway: getComputedStyle(arrow).animationName
    });
    return {
      host: host,
      wrap: pick(".wrap"),
      label: pick(".label"),
      badge: pick(".badge"),
      arrow: arrow,
      halo: pick(".halo")
    };
  }
})"""

RIPPLE_SCRIPT = "(() => { if (globalThis.__maxCursorRipple) globalThis.__maxCursorRipple(); })()"


def overlay_script(
    host: str,
    x: float = 0.0,
    y: float = 0.0,
    label: str = "",
    visible: bool = False,
    badge: bool = True,
    install: bool = False,
) -> str:
    """The script that draws or clears the overlay, for one document.

    All values travel as JSON, so no page or step text reaches the script's
    markup; the page cannot name the host element, and its content is set
    with ``textContent``.
    """
    state = {
        "host": host,
        "x": x,
        "y": y,
        "label": label,
        "visible": visible,
        "badge": badge,
        "install": install,
    }
    return f"({_OVERLAY})({json.dumps(state, separators=(',', ':'))})"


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
