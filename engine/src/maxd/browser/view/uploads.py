"""The upload and screenshot half of ``BrowserView``.

Moved out of ``adapter.py`` without changing a line of behaviour (task 562),
so that module keeps room for the tab readers the open pull requests add.
``BrowserView`` inherits these methods; nothing else calls them.
"""

from pathlib import Path

from playwright.async_api import ElementHandle, FileChooser, FilePayload, Page

from maxd.browser.driver import ChromeSession, UploadRefusal
from maxd.browser.driver.inputs import FileInputCheck, InputFrame
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.driver.types import ElementRef, Screenshot
from maxd.browser.labels import mark_placements
from maxd.browser.snapshot import SnapshotLine


class UploadsView:
    """Screenshots, downloads, file choosers and the upload calls, for one run's page.

    The view these methods belong to holds the session and the run id; the
    annotations below name them so both modules type-check.
    """

    _session: ChromeSession
    _run_id: str
    _mark_lines: tuple[SnapshotLine, ...]
    _mark_viewport: tuple[int, int]
    _mark_url: str

    async def screenshot(
        self, element: tuple[str, ElementRef] | None, approved: ApprovedRead
    ) -> Screenshot:
        """A PNG of the run's current tab, or of one element of its latest view (a ref and
        what the view issued for it), saved in the run's folder; it never opens a tab."""
        files = self._session.files
        if element is None:
            # Marks only while the tab still shows the page the snapshot
            # read; a page that moved on gets a plain picture, never badges
            # standing on the wrong elements (task 559). The approved read
            # guards the URL for the whole capture.
            marks = (
                mark_placements(self._mark_lines, *self._mark_viewport)
                if self._mark_url and approved.url == self._mark_url
                else ()
            )
            png = await self._session.approved_image(
                self._run_id, approved, lambda page: files.screenshot(page, marks)
            )
        else:
            ref, issued = element
            png = await self._session.approved_image(
                self._run_id, approved, lambda page: files.element_screenshot(page, ref, issued)
            )
        return Screenshot(png, files.save_screenshot(self._run_id, png))

    async def screenshot_masked(
        self, mask_refs: frozenset[str], approved: ApprovedRead
    ) -> Screenshot:
        """A PNG of the run's current tab with the secret fields covered (task 310).

        The mask is built from the refs of the snapshot that just read
        them, so a filled value never reaches the model through a
        screenshot. The mask is required, never optional: an unmasked
        shot is the plain :meth:`screenshot`, not a default. The shot
        goes through the same approved-read guard as the plain one.
        """
        files = self._session.files

        async def take(page: Page) -> bytes:
            return await files.screenshot_masked(
                page, [page.locator(f"aria-ref={ref}") for ref in sorted(mask_refs)]
            )

        png = await self._session.approved_image(self._run_id, approved, take)
        return Screenshot(png, files.save_screenshot(self._run_id, png))

    def downloads_dir(self) -> Path:
        """Where this run's downloads land; it may not exist yet."""
        return self._session.files.downloads_dir(self._run_id)

    def download_sources(self) -> dict[str, tuple[str | None, int, int]]:
        """Kept download name -> (source URL or ``None``, device, inode) (task 398)."""
        return self._session.files.download_sources(self._run_id)

    def chooser(self) -> FileChooser | None:
        """The file chooser a page of this run opened and nobody answered yet."""
        return self._session.files.chooser(self._run_id)

    async def input_frame(self, ref: str, issued: ElementRef) -> InputFrame:
        """The frame holding the input ``ref`` names (task 327)."""
        files = self._session.files
        return await self._session.on_page(
            self._run_id, lambda page: files.input_frame(page, ref, issued)
        )

    async def chooser_frame(self, chooser: FileChooser) -> InputFrame:
        """The frame holding the input that opened ``chooser`` (task 327)."""
        return await self._session.files.chooser_frame(chooser)

    async def upload(
        self,
        chooser: FileChooser,
        files: list[FilePayload],
        refusal: UploadRefusal,
        detached: bool = False,
    ) -> None:
        """Answer ``chooser`` with ``files``, if it is still on the run's current tab.

        The files are buffers the tool read after the gate, never paths.
        """
        run_files = self._session.files
        await self._session.on_page(
            self._run_id,
            lambda page: run_files.answer(self._run_id, chooser, files, page, refusal, detached),
        )

    async def handle_frame_url(self, handle: ElementHandle) -> str:
        """The URL of the frame holding the captured input handle now (task 327)."""
        return await self._session.files.handle_frame_url(handle)

    async def dispose_handle(self, handle: ElementHandle) -> None:
        """Release the captured input handle when the upload call ends."""
        await self._session.files.dispose_handle(handle)

    async def check_file_input(self, handle: ElementHandle, ref: str | None) -> FileInputCheck:
        """Refuse unless the handle is a file input; return the check."""
        return await self._session.files.check_file_input(handle, ref)

    async def fill_file_input(
        self, handle: ElementHandle, files: list[FilePayload], refusal: UploadRefusal
    ) -> None:
        """Give ``files`` to the captured file input handle; no chooser opens.

        The handle is the one capture took before the gate (task 327
        round 5); no ref is resolved again after it, and no session lock
        is taken between the recheck and the fill. The files are buffers
        the tool read after the gate, never paths.
        """
        await self._session.move_cursor_to(self._run_id, handle, "upload")
        await self._session.files.fill_file_input(handle, files, refusal)

    async def drop_files(
        self, handle: ElementHandle, files: list[FilePayload], refusal: UploadRefusal
    ) -> None:
        """Drop ``files`` on the captured drop zone handle (task 504)."""
        await self._session.files.drop_files(handle, files, refusal)
