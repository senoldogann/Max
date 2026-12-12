"""Each run's downloads, file choosers and screenshots: a thin adapter (task 257).

A download a run's tab starts is copied into ``<runs_dir>/<run_id>/downloads``
under a safe, unique name and reported as a notice with its size. Chrome's
progress events cancel a download that passes the cap mid-transfer, and the
finished size is checked again before the copy. Max never opens a download.
A file chooser is intercepted, so no native dialog appears: it waits as the
run's pending chooser until ``browser_upload`` answers it or a newer one
replaces it.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from playwright.async_api import Download, FileChooser, FilePayload, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.act import resolve_ref
from maxd.browser.driver.files_logic import (
    chooser_notice,
    clip_to_viewport,
    failed_notice,
    is_safe_run_id,
    over_cap,
    safe_file_name,
    saved_notice,
    still_downloading_notice,
    too_large_notice,
    unique_name,
)
from maxd.browser.driver.types import (
    BrowserConfig,
    BrowserDriverError,
    ElementRef,
    TargetNotActionableError,
)
from maxd.json_types import JsonObject, JsonValue

_LOG = logging.getLogger(__name__)
#: How often a navigation that turned into a download checks that it arrived.
_START_POLL_S = 0.02

_IS_FILE_INPUT = "(node) => node instanceof HTMLInputElement && node.type === 'file'"
# window.origin is the document's origin: an about:blank iframe inherits
# its parent's there, while location.origin is "null" for its opaque URL.
# A file: frame is the reverse (window.origin "null", location.origin
# "file://"), so the opaque one falls back to the other; a sandboxed or
# data: frame is "null" in both and is refused by the tool.
_FRAME_IDENTITY = (
    "() => [window.location.href, "
    "window.origin !== 'null' ? window.origin : window.location.origin]"
)

type _Send = Callable[[str, JsonObject], Awaitable[JsonObject]]


@dataclass(frozen=True, slots=True)
class InputFrame:
    """The frame holding a file input: its URL and its origin (task 327).

    The origin is the frame document's origin read in that frame, so a
    cross-origin iframe names itself, an about:blank iframe names its
    parent, and a sandboxed or data: frame reports the opaque ``"null"``.
    """

    url: str
    origin: str


@dataclass(frozen=True, slots=True)
class Screenshot:
    """A PNG of a run's tab and the file it was saved to."""

    png: bytes = field(repr=False)
    path: Path


def _bytes(value: JsonValue) -> int:
    """A CDP byte count; Chrome sends numbers, and 0 when it does not know yet."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0
    return int(value)


def _input_frame(raw: object, what: str) -> InputFrame:
    """An evaluated ``[href, origin]`` pair as an ``InputFrame``, or a driver error."""
    if isinstance(raw, list):
        pair = cast("list[object]", raw)
        if len(pair) == 2 and isinstance(pair[0], str) and isinstance(pair[1], str):
            return InputFrame(pair[0], pair[1])
    raise BrowserDriverError(f"{what} has no page URL; look again")


def _logged[T](task: "asyncio.Task[T]") -> None:
    """Retrieve a background step that failed (its page went away), so it is logged once."""
    if not task.cancelled() and (error := task.exception()) is not None:
        _LOG.warning("browser_files_step_failed", extra={"error": str(error)})


class RunFiles:
    """Per-run downloads into the run's folder, and its pending file chooser."""

    def __init__(self, config: BrowserConfig, note: Callable[[str, str], None]) -> None:
        self._runs_dir = config.runs_dir
        self._max_bytes = config.max_download_bytes
        self._timeout_ms = config.action_timeout_ms
        self._note = note
        self._saving: dict[str, dict[asyncio.Task[None], str]] = {}
        self._started: dict[str, int] = {}
        self._too_large: dict[str, set[tuple[str, str]]] = {}
        self._choosers: dict[str, FileChooser] = {}
        self._naming = asyncio.Lock()

    def run_dir(self, run_id: str) -> Path:
        if not is_safe_run_id(run_id):
            raise ValueError(f"run id cannot name a folder: {run_id!r}")
        return self._runs_dir / run_id

    def downloads_dir(self, run_id: str) -> Path:
        """Where the run's downloads land; it may not exist yet."""
        return self.run_dir(run_id) / "downloads"

    def watch(self, run_id: str, page: Page) -> None:
        """Keep the downloads and intercept the file choosers of one of the run's tabs."""
        page.on("download", lambda download: self._on_download(run_id, download))
        page.on("filechooser", lambda chooser: self._on_chooser(run_id, chooser))

    async def track(self, run_id: str, page: Page) -> None:
        """Hear Chrome's download progress on ``page``, to cancel one past the cap."""
        cdp = await page.context.new_cdp_session(page)
        send = cast(_Send, cdp.send)
        await send("Page.enable", {})
        names: dict[str, tuple[str, str]] = {}

        def begin(event: JsonObject) -> None:
            guid, url, name = event.get("guid"), event.get("url"), event.get("suggestedFilename")
            if isinstance(guid, str) and isinstance(url, str) and isinstance(name, str):
                names[guid] = (url, name)

        def progress(event: JsonObject) -> None:
            guid = event.get("guid")
            if event.get("state") != "inProgress" or not isinstance(guid, str):
                return
            key = names.get(guid)
            refused = self._too_large.setdefault(run_id, set())
            if key is None or key in refused:
                return
            received, total = _bytes(event.get("receivedBytes")), _bytes(event.get("totalBytes"))
            if over_cap(received, total, self._max_bytes):
                refused.add(key)
                cancel = asyncio.ensure_future(send("Browser.cancelDownload", {"guid": guid}))
                cancel.add_done_callback(_logged)

        cdp.on("Page.downloadWillBegin", begin)
        cdp.on("Page.downloadProgress", progress)

    def track_later(self, run_id: str, page: Page) -> None:
        """``track`` from a synchronous event handler."""
        asyncio.ensure_future(self.track(run_id, page)).add_done_callback(_logged)

    def started(self, run_id: str) -> int:
        """How many downloads the run's tabs have started so far."""
        return self._started.get(run_id, 0)

    async def wait_started(self, run_id: str, before: int, timeout_s: float) -> None:
        """Wait, at most ``timeout_s``, for a download after the first ``before``."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while self.started(run_id) <= before and loop.time() < deadline:
            await asyncio.sleep(_START_POLL_S)

    async def finish(self, run_id: str, timeout_s: float) -> None:
        """Wait, at most ``timeout_s``, for the run's downloads; note the ones still going."""
        saving = dict(self._saving.get(run_id, {}))
        if not saving:
            return
        _, pending = await asyncio.wait(saving, timeout=timeout_s)
        for task in pending:
            self._note(run_id, still_downloading_notice(saving[task]))

    def chooser(self, run_id: str) -> FileChooser | None:
        """The run's pending file chooser, if a page opened one."""
        return self._choosers.get(run_id)

    async def answer(
        self, run_id: str, chooser: FileChooser, files: list[FilePayload], page: Page
    ) -> None:
        """Give ``files`` to the chooser, if it is still the run's and on its current tab.

        The files arrive as buffers, never as paths: the tool read them after
        the gate, so what the page gets is what was checked.
        """
        if self._choosers.get(run_id) is not chooser or chooser.page is not page:
            raise BrowserDriverError("the file chooser is gone; open it again")
        del self._choosers[run_id]
        await chooser.set_files(files, timeout=self._timeout_ms)

    async def screenshot(self, page: Page) -> bytes:
        """A PNG of the page's viewport, as the owner would see the tab."""
        return await page.screenshot(type="png", timeout=self._timeout_ms)

    async def element_screenshot(self, page: Page, ref: str, issued: ElementRef) -> bytes:
        """A PNG of one element of the page's latest view, clipped to the viewport (task 327).

        A tall element is shot as its visible part only: an unbounded PNG
        would hand the model a picture taller than the tab it came from.
        """
        locator = await resolve_ref(page, ref, {ref: issued}, self._timeout_ms)
        await locator.scroll_into_view_if_needed(timeout=self._timeout_ms)
        box = await locator.bounding_box(timeout=self._timeout_ms)
        if box is None:
            raise BrowserDriverError(f"ref {ref} has no box on the page; look again")
        width, height = await self._viewport(page)
        clipped = clip_to_viewport(
            (box["x"], box["y"], box["width"], box["height"]), float(width), float(height)
        )
        if clipped is None:
            raise BrowserDriverError(f"ref {ref} is outside the viewport; look again")
        x, y, clip_width, clip_height = clipped
        return await page.screenshot(
            type="png",
            timeout=self._timeout_ms,
            clip={"x": x, "y": y, "width": clip_width, "height": clip_height},
        )

    async def _viewport(self, page: Page) -> tuple[float, float]:
        """The tab's viewport in CSS pixels, from CDP (task 327).

        ``window.innerWidth`` is the page's own world and a page can
        redefine it; the layout metrics cannot be talked into a size the
        tab does not have, with or without a Playwright viewport.
        """
        cdp = await page.context.new_cdp_session(page)
        try:
            metrics = await cast(_Send, cdp.send)("Page.getLayoutMetrics", {})
        finally:
            with suppress(PlaywrightError):
                await cdp.detach()
        viewport = metrics.get("cssLayoutViewport")
        if not isinstance(viewport, dict):
            raise BrowserDriverError("the browser did not report the tab's size; look again")
        width, height = viewport.get("clientWidth"), viewport.get("clientHeight")
        if not isinstance(width, int | float) or not isinstance(height, int | float):
            raise BrowserDriverError("the browser did not report the tab's size; look again")
        return float(width), float(height)

    async def input_frame(self, page: Page, ref: str, issued: ElementRef) -> InputFrame:
        """The frame holding the element ``ref`` names (task 327).

        The locator evaluates in its own frame, so a file input inside a
        cross-origin iframe reports the iframe, not the top page.
        """
        locator = await resolve_ref(page, ref, {ref: issued}, self._timeout_ms)
        raw = await locator.evaluate(_FRAME_IDENTITY, timeout=self._timeout_ms)
        return _input_frame(raw, f"ref {ref}")

    async def chooser_frame(self, chooser: FileChooser) -> InputFrame:
        """The frame holding the input that opened ``chooser`` (task 327).

        A cross-origin iframe's input opens the same page-level chooser as
        the top page's, and the iframe is what receives the file, so the
        frame is read through the chooser's element, never the top page.
        """
        try:
            raw = await asyncio.wait_for(
                chooser.element.evaluate(_FRAME_IDENTITY), self._timeout_ms / 1000
            )
        except (PlaywrightError, TimeoutError) as error:
            raise BrowserDriverError("the file chooser's frame is gone; open it again") from error
        return _input_frame(raw, "the file chooser")

    async def fill_file_input(
        self, page: Page, ref: str, issued: ElementRef, files: list[FilePayload]
    ) -> None:
        """Give ``files`` straight to a file input of the latest view; no chooser opens.

        The files arrive as buffers, never as paths (see ``answer``).
        """
        locator = await resolve_ref(page, ref, {ref: issued}, self._timeout_ms)
        if not await locator.evaluate(_IS_FILE_INPUT, timeout=self._timeout_ms):
            raise TargetNotActionableError(
                f"ref {ref} is not a file input; click it with browser_act to open its file "
                "chooser, then call browser_upload without a ref"
            )
        await locator.set_input_files(files, timeout=self._timeout_ms)

    def save_screenshot(self, run_id: str, png: bytes) -> Path:
        """Write a PNG into the run's screenshots folder under the next free number."""
        folder = self.run_dir(run_id) / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        number = len(list(folder.glob("screenshot-*.png"))) + 1
        path = folder / f"screenshot-{number}.png"
        path.write_bytes(png)
        return path

    def forget(self, run_id: str) -> None:
        """The run ended: stop its downloads and drop its chooser."""
        for task in self._saving.pop(run_id, {}):
            task.cancel()
        self._started.pop(run_id, None)
        self._too_large.pop(run_id, None)
        self._choosers.pop(run_id, None)

    def clear(self) -> None:
        for run_id in (*self._saving, *self._choosers):
            self.forget(run_id)

    def _on_chooser(self, run_id: str, chooser: FileChooser) -> None:
        self._choosers[run_id] = chooser
        self._note(run_id, chooser_notice(chooser.is_multiple()))

    def _on_download(self, run_id: str, download: Download) -> None:
        self._started[run_id] = self.started(run_id) + 1
        name = safe_file_name(download.suggested_filename)
        task = asyncio.ensure_future(self._save(run_id, download, name))
        saving = self._saving.setdefault(run_id, {})
        saving[task] = name
        task.add_done_callback(lambda done: saving.pop(done, None))

    async def _save(self, run_id: str, download: Download, name: str) -> None:
        key = (download.url, download.suggested_filename)
        try:
            failure = await download.failure()
            if failure is not None:
                too_large = key in self._too_large.get(run_id, set())
                self._note(
                    run_id,
                    too_large_notice(name, self._max_bytes)
                    if too_large
                    else failed_notice(name, failure),
                )
                return
            size = (await download.path()).stat().st_size
            if size > self._max_bytes:
                self._note(run_id, too_large_notice(name, self._max_bytes))
                return
            self._note(run_id, saved_notice(await self._keep(run_id, download, name), size))
        except PlaywrightError as error:
            _LOG.warning("browser_download_failed", extra={"error": str(error)})
            self._note(run_id, failed_notice(name, "the browser lost it"))
        except asyncio.CancelledError:
            with suppress(PlaywrightError):
                await download.cancel()
            raise
        finally:
            with suppress(PlaywrightError):
                await download.delete()

    async def _keep(self, run_id: str, download: Download, name: str) -> str:
        """Copy the finished download into the run's folder; return the name it got."""
        folder = self.downloads_dir(run_id)
        async with self._naming:
            folder.mkdir(parents=True, exist_ok=True)
            final = unique_name(name, frozenset(path.name for path in folder.iterdir()))
            await download.save_as(folder / final)
        return final
