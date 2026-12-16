"""Each run's downloads, file choosers and screenshots: a thin adapter (task 257).

A download a run's tab starts is copied into ``<runs_dir>/<run_id>/downloads``
under a safe, unique name and reported with its size; Chrome's progress
events cancel one past the cap mid-transfer, and the finished size is
checked again before the copy. Max never opens a download. Where the
file came from is kept under the name it got, with the kept file's
device and inode (task 398; see ``_source_url``), so an upload can tell
whether the very file that was kept is going back to its site; only
that URL's origin is ever derived from it.
A file chooser is intercepted, so no native dialog appears: it waits as
the run's pending chooser until ``browser_upload`` answers it or a
newer one replaces it.
"""

import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from playwright.async_api import (
    CDPSession,
    Download,
    ElementHandle,
    FileChooser,
    FilePayload,
    Locator,
    Page,
)
from playwright.async_api import Error as PlaywrightError

from maxd.browser.cdp import cdp_on
from maxd.browser.driver.act import resolve_ref
from maxd.browser.driver.drop import PageDrops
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
from maxd.browser.driver.inputs import FileInputCheck, FileInputs, InputFrame
from maxd.browser.driver.shutdown import DRIVER_STOP_TIMEOUT_SECONDS, bounded_step
from maxd.browser.driver.types import (
    BrowserConfig,
    BrowserDriverError,
    ElementRef,
    UploadRefusal,
)
from maxd.browser.labels import REMOVE_OVERLAY_SCRIPT, RefMark, overlay_script
from maxd.json_types import JsonObject, JsonValue

_LOG = logging.getLogger(__name__)
#: How often a navigation that turned into a download checks that it arrived.
_START_POLL_S = 0.02

type _Send = Callable[[str, JsonObject], Awaitable[JsonObject]]


def _bytes(value: JsonValue) -> int:
    """A CDP byte count; Chrome sends numbers, and 0 when it does not know yet."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0
    return int(value)


def _logged[T](task: "asyncio.Task[T]") -> None:
    """Retrieve a background step that failed (its page went away), so it is logged once."""
    if not task.cancelled() and (error := task.exception()) is not None:
        _LOG.warning("browser_files_step_failed", extra={"error": str(error)})


def _source_url(download: Download) -> str | None:
    """The URL a download came from, for its origin, or ``None`` (task 398).

    An http(s) or ``file:`` download came from the site that served
    it, not the page that linked to it: site B linking to site A's
    statement leaves the tab on B, and the file is A's all the same;
    a redirecting URL is the serving site's by the time it starts. A
    ``blob:`` download carries its maker's origin inside its URL
    (``blob:<origin>/<id>``), that frame's origin even inside a
    cross-origin iframe. A ``data:`` download is always unknown:
    its URL names no site, and the download event does not say which
    frame or window made it, so the tab it lands in cannot be
    credited with it -- not even when every frame in the tab is one
    site's, because another window can navigate an adopted popup to
    a ``data:`` download while the popup still shows that site, and
    a snapshot of the tab races that navigation anyway. Crediting
    the top page would let site A's file go back to site B unasked.
    Any other scheme is unknown too.
    """
    scheme = urlsplit(download.url).scheme.lower()
    if scheme in ("http", "https", "file"):
        return download.url
    if scheme == "blob":
        inner = download.url[len("blob:") :]
        if urlsplit(inner).scheme.lower() in ("http", "https", "file"):
            return inner
    return None


async def _discard(download: Download) -> None:
    try:
        await download.cancel()
    finally:
        await download.delete()


class RunFiles:
    """Per-run downloads into the run's folder, and its pending file chooser."""

    def __init__(self, config: BrowserConfig, note: Callable[[str, str], None]) -> None:
        self._runs_dir = config.runs_dir
        self._max_bytes = config.max_download_bytes
        self._publish = config.publish_download
        self._timeout_ms = config.action_timeout_ms
        self._inputs = FileInputs(config.action_timeout_ms)
        self._drops = PageDrops(config.action_timeout_ms)
        self._note = note
        self._saving: dict[str, dict[asyncio.Task[None], str]] = {}
        self._started: dict[str, int] = {}
        self._watching: dict[str, set[Page]] = {}
        self._too_large: dict[str, Counter[tuple[Page, str, str]]] = {}
        self._choosers: dict[str, FileChooser] = {}
        #: Each tab's download-progress CDP session, detached when the
        #: tab is forgotten (task 724, finding 3).
        self._track_sessions: dict[Page, CDPSession] = {}
        #: Run id -> kept file name -> (source URL or ``None``, the
        #: kept file's device, its inode), the URL read when the
        #: download started (task 398; see ``_source_url``). The
        #: identity is part of the record: a different file later
        #: renamed over the kept name is not the download.
        self._download_sources: dict[str, dict[str, tuple[str | None, int, int]]] = {}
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
        self._watching.setdefault(run_id, set()).add(page)

        def receive(download: Download) -> None:
            if page in self._watching.get(run_id, ()):
                self._on_download(run_id, page, download)
            else:
                asyncio.create_task(_discard(download)).add_done_callback(_logged)

        page.on("download", receive)
        page.on(
            "filechooser",
            lambda chooser: (
                self._on_chooser(run_id, chooser)
                if page in self._watching.get(run_id, ())
                else None
            ),
        )

    async def track(self, run_id: str, page: Page) -> None:
        """Hear Chrome's download progress on ``page``, to cancel one past the cap."""
        cdp = await page.context.new_cdp_session(page)
        send = cast(_Send, cdp.send)
        await send("Page.enable", {})
        if page not in self._watching.get(run_id, ()):
            # The tab closed while this attached: leave nothing behind.
            await bounded_step("tab_cdp_detach", cdp.detach(), DRIVER_STOP_TIMEOUT_SECONDS)
            return
        previous = self._track_sessions.pop(page, None)
        if previous is not None:
            await bounded_step("tab_cdp_detach", previous.detach(), DRIVER_STOP_TIMEOUT_SECONDS)
        self._track_sessions[page] = cdp
        names: dict[str, tuple[str, str]] = {}

        def begin(event: JsonObject) -> None:
            if page not in self._watching.get(run_id, ()):
                return
            guid, url, name = event.get("guid"), event.get("url"), event.get("suggestedFilename")
            if isinstance(guid, str) and isinstance(url, str) and isinstance(name, str):
                names[guid] = (url, name)

        def progress(event: JsonObject) -> None:
            guid = event.get("guid")
            if not isinstance(guid, str) or page not in self._watching.get(run_id, ()):
                return
            if event.get("state") != "inProgress":
                names.pop(guid, None)
                return
            key = names.get(guid)
            if key is None:
                return
            received, total = _bytes(event.get("receivedBytes")), _bytes(event.get("totalBytes"))
            if over_cap(received, total, self._max_bytes):
                names.pop(guid)
                self._too_large.setdefault(run_id, Counter())[(page, *key)] += 1
                cancel = asyncio.ensure_future(send("Browser.cancelDownload", {"guid": guid}))
                cancel.add_done_callback(_logged)

        cdp_on(cdp, "Page.downloadWillBegin", begin)
        cdp_on(cdp, "Page.downloadProgress", progress)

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

    def download_sources(self, run_id: str) -> dict[str, tuple[str | None, int, int]]:
        """Kept download name -> (source URL or ``None``, device, inode).

        A copy: the caller derives each origin from the URL with the
        same function it uses for the upload's destination, so the two
        compare alike, and trusts it only for a file whose device and
        inode are the recorded ones (task 398). A file with no entry,
        or a different identity under a kept name, is of unknown origin.
        """
        return dict(self._download_sources.get(run_id, {}))

    async def answer(
        self,
        run_id: str,
        chooser: FileChooser,
        files: list[FilePayload],
        page: Page,
        refusal: UploadRefusal,
        detached: bool = False,
    ) -> None:
        """Give ``files`` to the chooser, if still the run's and on its current tab.

        Buffers, never paths: the tool read them after the gate, so what
        the page gets is what was checked.
        """
        if self._choosers.get(run_id) is not chooser or chooser.page is not page:
            raise BrowserDriverError("the file chooser is gone; open it again")
        del self._choosers[run_id]
        await self._inputs.answer_chooser(chooser, files, refusal, detached)

    async def screenshot(self, page: Page, marks: tuple[RefMark, ...] = ()) -> bytes:
        """A PNG of the page's viewport, carrying the snapshot's ref marks (task 559).

        The badges are a page overlay drawn for the shot and removed right
        after, on every path, so the page the owner sees is left as it was.
        """
        if not marks:
            return await page.screenshot(type="png", timeout=self._timeout_ms)
        await page.evaluate(overlay_script(marks))
        try:
            return await page.screenshot(type="png", timeout=self._timeout_ms)
        finally:
            with suppress(PlaywrightError):
                await page.evaluate(REMOVE_OVERLAY_SCRIPT)

    async def screenshot_masked(self, page: Page, mask: list[Locator]) -> bytes:
        """A PNG of the page's viewport with the secret fields covered.

        ``mask`` covers the secret fields (task 310): a masked shot
        never shows a filled value, even one the page rendered. The
        mask is required, never optional: an unmasked shot of a run
        with a registered secret is a different call, not a default.
        """
        return await page.screenshot(type="png", timeout=self._timeout_ms, mask=mask)

    async def element_screenshot(self, page: Page, ref: str, issued: ElementRef) -> bytes:
        """A PNG of one element of the latest view, clipped to the viewport (task 327).

        A tall element is shot as its visible part only.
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
        redefine it; the layout metrics cannot be talked into a size.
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
        """The frame holding the element ``ref`` names, with its handle (see inputs.py)."""
        return await self._inputs.input_frame(page, ref, issued)

    async def handle_frame_url(self, handle: ElementHandle) -> str:
        """The URL of ``handle``'s frame now (see inputs.py)."""
        return await self._inputs.handle_frame_url(handle)

    async def check_file_input(self, handle: ElementHandle, ref: str | None) -> FileInputCheck:
        """Refuse unless ``handle`` is a file input; return the check."""
        return await self._inputs.check_file_input(handle, ref)

    async def dispose_handle(self, handle: ElementHandle) -> None:
        """Release an element handle (see inputs.py)."""
        await self._inputs.dispose_handle(handle)

    async def chooser_frame(self, chooser: FileChooser) -> InputFrame:
        """The frame holding the input that opened ``chooser`` (see inputs.py)."""
        return await self._inputs.chooser_frame(chooser)

    async def fill_file_input(
        self, handle: ElementHandle, files: list[FilePayload], refusal: UploadRefusal
    ) -> None:
        """Give ``files`` straight to the captured file input (see inputs.py)."""
        await self._inputs.fill_file_input(handle, files, refusal)

    async def drop_files(
        self, handle: ElementHandle, files: list[FilePayload], refusal: UploadRefusal
    ) -> None:
        """Drop ``files`` on the captured drop zone (task 504, see drop.py)."""
        await self._drops.give(handle, files, refusal)

    def save_screenshot(self, run_id: str, png: bytes) -> Path:
        """Write a PNG into the run's screenshots folder under the next free number."""
        folder = self.run_dir(run_id) / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        number = len(list(folder.glob("screenshot-*.png"))) + 1
        path = folder / f"screenshot-{number}.png"
        path.write_bytes(png)
        return path

    async def forget_page(self, run_id: str, page: Page) -> None:
        """One tab is gone: stop watching it, drop its chooser and its
        download-progress session (task 724, finding 3). The run's
        downloads and other tabs stay."""
        watching = self._watching.get(run_id)
        if watching is not None:
            watching.discard(page)
        too_large = self._too_large.get(run_id)
        if too_large is not None:
            for key in [key for key in too_large if key[0] is page]:
                del too_large[key]
        chooser = self._choosers.get(run_id)
        if chooser is not None and chooser.page is page:
            self._choosers.pop(run_id, None)
        cdp = self._track_sessions.pop(page, None)
        if cdp is not None:
            await bounded_step("tab_cdp_detach", cdp.detach(), DRIVER_STOP_TIMEOUT_SECONDS)

    async def forget(self, run_id: str) -> None:
        """The run ended: stop its downloads and drop its chooser."""
        for task in self._saving.pop(run_id, {}):
            task.cancel()
        pages = self._watching.pop(run_id, set())
        self._started.pop(run_id, None)
        self._too_large.pop(run_id, None)
        self._choosers.pop(run_id, None)
        self._download_sources.pop(run_id, None)
        for page in pages:
            cdp = self._track_sessions.pop(page, None)
            if cdp is not None:
                await bounded_step("tab_cdp_detach", cdp.detach(), DRIVER_STOP_TIMEOUT_SECONDS)

    async def clear(self) -> None:
        for run_id in tuple(self._watching):
            await self.forget(run_id)
        for page in tuple(self._track_sessions):
            cdp = self._track_sessions.pop(page)
            await bounded_step("tab_cdp_detach", cdp.detach(), DRIVER_STOP_TIMEOUT_SECONDS)

    def _on_chooser(self, run_id: str, chooser: FileChooser) -> None:
        self._choosers[run_id] = chooser
        self._note(run_id, chooser_notice(chooser.is_multiple()))

    def _on_download(self, run_id: str, page: Page, download: Download) -> None:
        self._started[run_id] = self.started(run_id) + 1
        name = safe_file_name(download.suggested_filename)
        # Where the file came from, read now, when the download
        # starts: the tab may navigate while it is still arriving.
        source = _source_url(download)
        task = asyncio.ensure_future(self._save(run_id, page, download, name, source))
        saving = self._saving.setdefault(run_id, {})
        saving[task] = name
        task.add_done_callback(lambda done: saving.pop(done, None))

    async def _save(
        self, run_id: str, page: Page, download: Download, name: str, source_url: str | None
    ) -> None:
        key = (page, download.url, download.suggested_filename)
        try:
            failure = await download.failure()
            if failure is not None:
                # Playwright exposes no CDP guid on Download. Consume each
                # cancellation once, scoped to the page that started it.
                refused = self._too_large.get(run_id)
                too_large = refused is not None and refused[key] > 0
                if refused is not None and too_large:
                    refused[key] -= 1
                    if not refused[key]:
                        del refused[key]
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
            kept, device, inode = await self._keep(run_id, download, name)
            if self._publish is not None:
                await asyncio.to_thread(self._publish, run_id, kept)
            # Recorded before the notice, with no await between: a
            # file the run is told about always has its source recorded,
            # and the record for a kept name never changes (the next
            # download of the same name is kept under a new one). The
            # kept file's identity goes with it, so a different file
            # renamed over the name does not inherit the origin.
            self._download_sources.setdefault(run_id, {})[kept] = (source_url, device, inode)
            self._note(run_id, saved_notice(kept, size))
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

    async def _keep(self, run_id: str, download: Download, name: str) -> tuple[str, int, int]:
        """Copy the download into the run's folder; return its name and
        (device, inode), stated under the naming lock (task 398)."""
        folder = self.downloads_dir(run_id)
        async with self._naming:
            folder.mkdir(parents=True, exist_ok=True)
            final = unique_name(name, frozenset(path.name for path in folder.iterdir()))
            await download.save_as(folder / final)
            info = (folder / final).stat()
        return final, info.st_dev, info.st_ino
