"""One private download per engine, from blocking preparation through the last send."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from threading import Lock

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.types import Message, Receive, Scope, Send

from maxd.erase_generation import ERASE_GENERATION

_LOG = logging.getLogger(__name__)
_CHUNK = 64 * 1024
_MAX_BYTES = 16 * 1024 * 1024
_HEADERS = {
    "cache-control": "no-store",
    "content-disposition": 'attachment; filename="max-diagnostics.zip"',
    "x-content-type-options": "nosniff",
}


class _TransferLease:
    def __init__(self, slot: Lock) -> None:
        self._slot = slot
        self._late: asyncio.Task[bytes] | None = None

    async def build(self, builder: Callable[[], bytes]) -> bytes:
        task = asyncio.create_task(run_in_threadpool(builder))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # The worker may finish building after cancellation. Keep the global
            # slot until then, but no writer or transport can pick up its bytes.
            self._late = task
            raise

    def close(self) -> None:
        if self._late is None:
            self._slot.release()
        else:
            self._late.add_done_callback(self._finish_late)

    def _finish_late(self, worker: asyncio.Task[bytes]) -> None:
        try:
            if not worker.cancelled() and (error := worker.exception()) is not None:
                _LOG.warning(
                    "diagnostic_worker_failed_after_disconnect",
                    extra={"error_type": type(error).__name__},
                )
        finally:
            self._slot.release()


async def _chunks(data: bytes) -> AsyncIterator[bytes]:
    for offset in range(0, len(data), _CHUNK):
        yield data[offset : offset + _CHUNK]


class _TransferResponse(Response):
    media_type = "application/zip"

    def __init__(
        self,
        slot: Lock,
        build: Callable[[], bytes],
        authorize: Callable[[], Awaitable[None]],
    ) -> None:
        super().__init__()
        self._slot = slot
        self._build = build
        self._authorize = authorize
        self._erase_generation = ERASE_GENERATION.current()

    def _require_same_generation(self) -> None:
        if ERASE_GENERATION.moved_since(self._erase_generation):
            raise HTTPException(
                503,
                detail={"code": "diagnostic_export_invalidated"},
                headers={"cache-control": "no-store"},
            )

    async def _check(self) -> None:
        self._require_same_generation()
        await self._authorize()
        self._require_same_generation()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._check()
        if not self._slot.acquire(blocking=False):
            await JSONResponse(
                {"detail": {"code": "diagnostic_export_busy"}},
                status_code=409,
                headers={"cache-control": "no-store"},
            )(scope, receive, send)
            return
        lease = _TransferLease(self._slot)

        async def send_checked(message: Message) -> None:
            try:
                await self._check()
            except StarletteHTTPException:
                if message["type"] == "http.response.start":
                    raise
                # Headers already committed; abort instead of claiming a complete ZIP.
                raise ClientDisconnect from None
            # Backpressure can delay this checked chunk; it cannot be recalled.
            # Await it before checking or handing off any further chunk.
            await send(message)

        try:
            data = await lease.build(self._build)
            await self._check()
            if len(data) > _MAX_BYTES:
                raise HTTPException(
                    413,
                    detail={"code": "diagnostic_export_too_large"},
                    headers={"cache-control": "no-store"},
                )
            # Keep one bounded archive in memory. An erase cannot race a late
            # worker recreating a private archive on disk after the sweep.
            stream = StreamingResponse(
                _chunks(data),
                media_type=self.media_type,
                headers={**_HEADERS, "content-length": str(len(data))},
            )
            await stream(scope, receive, send_checked)
        finally:
            lease.close()


class DiagnosticsTransfers:
    """Share one instance across the Mac and tailnet route registrations."""

    def __init__(self) -> None:
        self._slot = Lock()

    def response(
        self, build: Callable[[], bytes], *, authorize: Callable[[], Awaitable[None]]
    ) -> Response:
        """Require current authentication and the live erase/shutdown gate on every check.

        The callback runs on the event loop; offload blocking identity lookups and
        recheck live state after waiting. Refusals raise HTTPException. Correlation
        identifiers and archive contents never confer authorization.
        """
        return _TransferResponse(self._slot, build, authorize)
