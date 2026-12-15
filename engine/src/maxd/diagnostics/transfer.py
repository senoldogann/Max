"""One private download per engine, from blocking preparation through the last send."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import ExitStack
from io import FileIO
from pathlib import Path
from threading import Lock

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.types import Receive, Scope, Send

from maxd.diagnostics.download_files import stage_download

_LOG = logging.getLogger(__name__)
_CHUNK = 64 * 1024
_HEADERS = {
    "cache-control": "no-store",
    "content-disposition": 'attachment; filename="max-diagnostics.zip"',
    "x-content-type-options": "nosniff",
}


class _TransferWork:
    def __init__(self, slot: Lock) -> None:
        self.stack = ExitStack()
        self._slot = slot
        self._late: asyncio.Task[object] | None = None

    async def run[T](self, work: Callable[[], T]) -> T:
        task = asyncio.create_task(run_in_threadpool(work))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # Raw task cancellation can reach us before the thread finishes.
            # Don't close its descriptor (or release the slot) out from under it.
            self._late = task
            raise

    def close(self) -> None:
        if self._late is None:
            self._finish()
        else:
            self._late.add_done_callback(self._finish_late)

    def _finish(self) -> None:
        try:
            self.stack.close()
        finally:
            self._slot.release()

    def _finish_late(self, worker: asyncio.Task[object]) -> None:
        try:
            if not worker.cancelled() and (error := worker.exception()) is not None:
                _LOG.warning(
                    "diagnostic_worker_failed_after_disconnect",
                    extra={"error_type": type(error).__name__},
                )
        finally:
            self._finish()


async def _chunks(
    file: FileIO, work: _TransferWork, check: Callable[[], None]
) -> AsyncIterator[bytes]:
    def read() -> bytes:
        try:
            check()
        except HTTPException as error:
            # Headers are already sent; stop this transfer rather than send extra data.
            raise ClientDisconnect from error
        return file.read(_CHUNK) or b""

    while chunk := await work.run(read):
        yield chunk


class _TransferResponse(Response):
    media_type = "application/zip"

    def __init__(
        self, directory: Path, slot: Lock, build: Callable[[], bytes], check: Callable[[], None]
    ) -> None:
        super().__init__()
        self._directory = directory
        self._slot = slot
        self._build = build
        self._check = check

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self._slot.acquire(blocking=False):
            await JSONResponse(
                {"detail": {"code": "diagnostic_export_busy"}},
                status_code=409,
                headers={"cache-control": "no-store"},
            )(scope, receive, send)
            return
        work = _TransferWork(self._slot)

        def prepare() -> tuple[FileIO, int]:
            data = self._build()
            return work.stack.enter_context(stage_download(self._directory, data)), len(data)

        try:
            file, length = await work.run(prepare)
            await work.run(self._check)
            stream = StreamingResponse(
                _chunks(file, work, self._check),
                media_type=self.media_type,
                headers={**_HEADERS, "content-length": str(length)},
            )
            await stream(scope, receive, send)
        finally:
            work.close()


class DiagnosticsTransfers:
    """Share one instance across the Mac and tailnet route registrations."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._slot = Lock()

    def response(self, build: Callable[[], bytes]) -> Response:
        return self.checked_response(build, lambda: None)

    def checked_response(self, build: Callable[[], bytes], check: Callable[[], None]) -> Response:
        return _TransferResponse(self._data_dir, self._slot, build, check)
