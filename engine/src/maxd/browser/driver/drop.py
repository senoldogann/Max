"""Dropping files on a page's drop zone: the record, the events, the read (task 504).

A page that takes files only through a drop zone has no file input and
opens no chooser: the files arrive as ``dragenter``, ``dragover`` and
``drop`` events carrying a ``DataTransfer``. Max builds that
``DataTransfer`` in the page's main world from the buffers it read after
the approval, never from paths on disk, so what the page gets is what the
owner saw on the card. CDP ``Input.dispatchDragEvent`` was refused for
this: its ``DragData.files`` names paths that the browser opens itself,
after Max's checks and outside them (task 504 design note).

The record is installed before the events, on the target's window in the
capture phase, so it sees the drop before a page handler can stop it. It
says a drop carrying exactly the expected names and sizes reached the
page, and whether the target was in the page at that moment. It cannot
say the page's own handler ran, that it read the files, or that a server
got them; it listens in the page's main world, so a page that dispatches
its own matching drop can forge it, as the upload record's paragraph in
``docs/architecture/browser.md`` already admits for ``input``.
"""

import asyncio
import base64
from contextlib import suppress
from typing import cast

from playwright.async_api import ElementHandle, FilePayload, JSHandle
from playwright.async_api import Error as PlaywrightError

from maxd.action_identity import TARGET_CHANGED
from maxd.browser.driver.types import (
    ApprovalTargetChangedError,
    UploadRefusal,
    UploadRefusedError,
    UploadReplacedError,
    UploadUnconfirmedError,
)
from maxd.browser.driver.upload_record import closed_upload_error
from maxd.browser.failures import is_closed, log_browser_failure

#: No record: the drop did not reach the page, or nothing can tell. Never
#: a success, and never a claim that nothing happened.
_UNCONFIRMED = (
    "Max could not confirm that the drop reached the page; the page may "
    "have the files. Look at the page before trying again."
)
#: The drop arrived but the target was already out of the page: a page
#: that still listens on it may hold the files, so the result says to look.
_REPLACED = (
    "The drop zone was no longer in the page when the files were given. "
    "Look at the page: if it does not show the files, call browser_upload "
    "again with the drop zone the page shows now."
)
#: One read: is the node still the page's? Nothing was given yet either way.
_CONNECTED = "(node) => node.isConnected === true"
#: Installed before the drop: a capture listener on the target's window
#: records, into an object only Max holds, whether a drop with exactly the
#: expected names and sizes arrived, and whether the target was connected
#: at that moment. A page's own drop of other files does not set the record,
#: but page script can fake a matching one: a confirmed drop means the page
#: was handed the files, never that it kept or uploaded them.
_INSTALL_RECORD = """(node, expected) => {
  const record = {reached: null, connected: null};
  const win = node.ownerDocument.defaultView;
  const listener = (event) => {
    const files = event.dataTransfer ? Array.from(event.dataTransfer.files) : [];
    if (files.length !== expected.length) return;
    for (let index = 0; index < expected.length; index += 1) {
      if (files[index].name !== expected[index][0]) return;
      if (files[index].size !== expected[index][1]) return;
    }
    record.reached = true;
    record.connected = node.isConnected;
    win.removeEventListener('drop', listener, true);
  };
  win.addEventListener('drop', listener, true);
  record.stop = () => win.removeEventListener('drop', listener, true);
  return record;
}"""
#: The three events a drop zone expects, with one DataTransfer of the
#: approved buffers. A File built here has no file-system entry behind it,
#: so a widget that reads ``webkitGetAsEntry`` gets nothing (see the note).
_DROP = """(node, files) => {
  const data = new DataTransfer();
  for (const [name, type, encoded] of files) {
    const binary = atob(encoded);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    data.items.add(new File([bytes], name, {type}));
  }
  for (const type of ['dragenter', 'dragover', 'drop']) {
    // composed: a zone inside a shadow root must reach the record's window listener.
    node.dispatchEvent(
      new DragEvent(type, {bubbles: true, cancelable: true, composed: true, dataTransfer: data}),
    );
  }
  return true;
}"""
_READ_RECORD = "(record) => { record.stop(); return record; }"
_STOP_RECORD = "(record) => record.stop()"


def _record_state(value: object) -> tuple[bool, bool | None]:
    """The record's two facts, or no record at all; nothing else is a success.

    ``True`` reached means a drop with exactly the expected names and sizes
    arrived; ``True`` connected means the target was in the page then, and
    ``None`` means the drop never arrived. Anything that is not the record
    object Max's own script returns reads as no record.
    """
    if not isinstance(value, dict):
        return False, None
    data = cast("dict[str, object]", value)
    connected = data.get("connected")
    return data.get("reached") is True, connected if isinstance(connected, bool) else None


def _payloads(files: list[FilePayload]) -> list[list[str]]:
    """Each file as the page's world gets it: name, type and base64 bytes."""
    return [
        [
            file["name"],
            file["mimeType"],
            base64.b64encode(file["buffer"]).decode("ascii"),
        ]
        for file in files
    ]


class PageDrops:
    """Drop files on one captured element, every wait bounded (task 504)."""

    def __init__(self, timeout_ms: int) -> None:
        self._timeout_ms = timeout_ms

    @property
    def _timeout_s(self) -> float:
        return self._timeout_ms / 1000

    async def give(
        self, handle: ElementHandle, files: list[FilePayload], refusal: UploadRefusal
    ) -> None:
        """Drop ``files`` on ``handle`` under a record, in the upload's order.

        The target is read as still in the page first, then the record is
        installed, then the live refusal is read last, then the three
        events are dispatched. A failure before the dispatch gave the page
        nothing, so it is target-changed; a failure or time-out in the
        dispatch may have landed, so it is unconfirmed. The record read
        decides the result: a matching drop with the target in the page
        is a success, a matching drop with the target gone says to look,
        and no record is unconfirmed.
        """
        if not await self._connected(handle):
            raise ApprovalTargetChangedError(TARGET_CHANGED)
        record = await self._install(handle, files)
        read_done = False
        try:
            # The refusal reads the gate's database state; a locked
            # database must wait in a thread, not on the loop (task 397).
            if denied := await asyncio.to_thread(refusal):
                raise UploadRefusedError(denied)
            try:
                await asyncio.wait_for(handle.evaluate(_DROP, _payloads(files)), self._timeout_s)
            except (PlaywrightError, TimeoutError) as error:
                reason = log_browser_failure("browser_upload", error)
                if is_closed(reason):
                    raise closed_upload_error(reason) from error
                raise UploadUnconfirmedError(_UNCONFIRMED) from error
            read_done = True
            await self._confirm(record)
        finally:
            await self._dispose(record, stop_listener=not read_done)

    async def _connected(self, handle: ElementHandle) -> bool:
        """Whether the target is still in the page; bounded like every step."""
        try:
            return bool(await asyncio.wait_for(handle.evaluate(_CONNECTED), self._timeout_s))
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise closed_upload_error(reason) from error
            raise ApprovalTargetChangedError(TARGET_CHANGED) from error

    async def _install(self, handle: ElementHandle, files: list[FilePayload]) -> JSHandle:
        """Install the record; no byte has left, so a failure is target-changed."""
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

    async def _confirm(self, record: JSHandle) -> None:
        """Read the record once after the drop; bounded.

        The read stops the listener itself. A failed read cannot tell, so
        it is unconfirmed; a closed browser keeps its own result.
        """
        try:
            state = await asyncio.wait_for(record.evaluate(_READ_RECORD), self._timeout_s)
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise closed_upload_error(reason) from error
            raise UploadUnconfirmedError(_UNCONFIRMED) from error
        reached, connected = _record_state(state)
        if not reached:
            raise UploadUnconfirmedError(_UNCONFIRMED)
        if connected is False:
            raise UploadReplacedError(_REPLACED)

    async def _dispose(self, record: JSHandle, *, stop_listener: bool) -> None:
        """Release the record; its failure changes no result.

        ``stop_listener`` is set when the read did not run, so a listener
        that never matched does not stay on the page with the files it saw.
        """
        if stop_listener:
            with suppress(PlaywrightError, TimeoutError):
                await asyncio.wait_for(record.evaluate(_STOP_RECORD), self._timeout_s)
        with suppress(PlaywrightError, TimeoutError):
            await asyncio.wait_for(record.dispose(), self._timeout_s)
