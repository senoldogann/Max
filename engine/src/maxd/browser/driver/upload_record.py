"""The in-page record an upload fill reads, and giving files under it.

Split out of ``driver/inputs.py`` so both files hold the size
limit. ``FileInputs`` provides ``_timeout_ms``; every wait here is
bounded by it.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress

from playwright.async_api import ElementHandle, FilePayload, JSHandle
from playwright.async_api import Error as PlaywrightError

from maxd.action_identity import TARGET_CHANGED
from maxd.browser.driver.types import (
    ApprovalTargetChangedError,
    BrowserClosedError,
    UploadRefusal,
    UploadRefusedError,
    UploadReplacedError,
    UploadUnconfirmedError,
)
from maxd.browser.failures import closed_hint, is_closed, log_browser_failure

_UNCONFIRMED = (
    "The browser did not confirm the upload; the page may already have the "
    "files. Look at the page before trying again."
)
#: The record says the input was already out of the page when the
#: files were given. A page that still holds that input and
#: listens on it has the files all the same, so the sentence
#: claims only what the record shows and tells the agent to look
#: first: it uploads again only if the page does not show them.
_REPLACED = (
    "The file input was no longer in the page when the files were given. "
    "Look at the page: if it does not show the files, call browser_upload "
    "again with the input the page shows now."
)
#: Installed on the input before the fill: a capture listener for
#: ``input`` records, into an object only Max holds, whether the
#: fill's own event (the expected names and sizes, in order, as
#: file objects other than the ones already held) reached the
#: window. What the record cannot tell is in the upload record
#: paragraph of docs/architecture/browser.md.
_INSTALL_RECORD = """(node, expected) => {
  const record = {inPage: null};
  const before = node.files ? Array.from(node.files) : [];
  const listener = (event) => {
    const files = node.files;
    if (!files || files.length !== expected.length) return;
    for (let index = 0; index < expected.length; index += 1) {
      if (files[index].name !== expected[index][0]) return;
      if (files[index].size !== expected[index][1]) return;
    }
    if (files.length === before.length
        && expected.every((unused, index) => files[index] === before[index])) return;
    record.inPage = event.composedPath().includes(node.ownerDocument.defaultView);
    node.removeEventListener('input', listener, {capture: true});
  };
  node.addEventListener('input', listener, {capture: true});
  record.stop = () => node.removeEventListener('input', listener, {capture: true});
  return record;
}"""
_READ_RECORD = "(record) => { record.stop(); return record.inPage; }"
_STOP_RECORD = "(record) => record.stop()"


def closed_upload_error(reason: str) -> BrowserClosedError:
    """The closed result, with its hint, instead of target-changed (round 7)."""
    return BrowserClosedError(
        f"The browser could not give the page the files: {reason}.{closed_hint(reason)}"
    )


class UploadRecord:
    """Install, read and remove the record; give files under it."""

    _timeout_ms: int

    @property
    def _timeout_s(self) -> float:
        return self._timeout_ms / 1000

    async def _give_with_record(
        self,
        handle: ElementHandle,
        files: list[FilePayload],
        refusal: UploadRefusal,
        give: Callable[[], Awaitable[None]],
        *,
        detached: bool = False,
    ) -> None:
        """Install the record, read the refusal, give the files, read the record.

        The one shape both paths share. The record read stops the
        listener itself; ``detached`` (the chooser element was out
        of the page from the start) makes an out-of-page reading a
        success, not replaced. On every path that skips or fails the read
        (a refusal, a failed fill, a failed read) disposing stops
        it instead, so a listener that never matched does not stay
        on the input holding the files it saw at the install.
        """
        record = await self._install_record(handle, files)
        read_done = False
        try:
            # The refusal reads the gate's database state; a locked
            # database must wait in a thread, not on the loop (task 397).
            if denied := await asyncio.to_thread(refusal):
                raise UploadRefusedError(denied)
            try:
                await asyncio.wait_for(give(), self._timeout_s)
            except (PlaywrightError, TimeoutError) as error:
                reason = log_browser_failure("browser_upload", error)
                if is_closed(reason):
                    raise closed_upload_error(reason) from error
                raise UploadUnconfirmedError(_UNCONFIRMED) from error
            in_page = await self._confirm_record(record)
            read_done = True
            if in_page is False and not detached:
                raise UploadReplacedError(_REPLACED)
            if in_page is not True and not (in_page is False and detached):
                raise UploadUnconfirmedError(_UNCONFIRMED)
        finally:
            await self._dispose_record(record, stop_listener=not read_done)

    async def _install_record(self, handle: ElementHandle, files: list[FilePayload]) -> JSHandle:
        """Install the in-page record on ``handle``; bounded like the other steps.

        The expected names and sizes travel as the install's
        argument, so the record can tell the fill's own ``input``
        event from one the page dispatches itself.
        This happens before any byte has left, so a failure or
        time-out gets the recheck's own failure result,
        target-changed, not unconfirmed; a closed browser keeps
        its own result.
        """
        expected = [[file["name"], len(file["buffer"])] for file in files]
        try:
            return await asyncio.wait_for(
                handle.evaluate_handle(_INSTALL_RECORD, expected), self._timeout_s
            )
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise closed_upload_error(reason) from error
            raise ApprovalTargetChangedError(TARGET_CHANGED) from error

    async def _confirm_record(self, record: JSHandle) -> bool | None:
        """Read the in-page record once after a successful fill; bounded.

        The read stops the listener, matched or not. ``True`` is a
        success, whatever the page did with the input afterwards;
        ``False`` is the replaced result; no record (no ``input``
        event matching the files reached the listener) is ``None``.
        A failed read and a time-out cannot tell, so they are
        unconfirmed; a closed browser keeps its own result.
        """
        try:
            in_page = await asyncio.wait_for(record.evaluate(_READ_RECORD), self._timeout_s)
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise closed_upload_error(reason) from error
            raise UploadUnconfirmedError(_UNCONFIRMED) from error
        return in_page if isinstance(in_page, bool) else None

    async def _dispose_record(self, record: JSHandle, *, stop_listener: bool) -> None:
        """Release the record handle; bounded, and its failure changes no result.

        ``stop_listener`` is set when the read did not run: the
        listener is removed first, under the same bound, so it
        does not stay on the input with its closure.
        """
        if stop_listener:
            with suppress(PlaywrightError, TimeoutError):
                await asyncio.wait_for(record.evaluate(_STOP_RECORD), self._timeout_s)
        with suppress(PlaywrightError, TimeoutError):
            await asyncio.wait_for(record.dispose(), self._timeout_s)
