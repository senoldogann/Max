"""Download a finished run artifact on the authenticated device API."""

import asyncio
import os
import re
from collections.abc import AsyncIterator
from threading import Lock
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from maxd.api.auth import device_sessions, require_device_token
from maxd.browser.driver.files_logic import is_safe_run_id
from maxd.settings import Settings
from maxd.store.run_artifacts import ArtifactStore, OpenArtifact

_CHUNK_BYTES = 64 * 1024
_MAX_DOWNLOADS = 4
_MEDIA_TYPE = "application/octet-stream"
_ARTIFACT_ID = re.compile(r"[0-9a-f]{32}")


class _Transfer:
    """Own the file across cancelled awaits, including a late pool worker."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._fd: int | None = None
        self._closed = False

    def open(self, store: ArtifactStore, run_id: str, artifact_id: str) -> OpenArtifact | None:
        artifact = store.open(run_id, artifact_id)
        if artifact is None:
            return None
        with self._lock:
            if self._closed:
                os.close(artifact.fd)
                return None
            self._fd = artifact.fd
        return artifact

    def read(self, amount: int) -> bytes:
        with self._lock:
            if self._fd is None:
                return b""
            # Cancellation can close the master while this pool worker still
            # runs. Its duplicate cannot be reused until this worker is done.
            fd = os.dup(self._fd)
        try:
            return os.read(fd, amount)
        finally:
            os.close(fd)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None


async def _chunks(
    transfer: _Transfer, remaining: int, revoked: asyncio.Event
) -> AsyncIterator[bytes]:
    while remaining and not revoked.is_set():
        chunk = await run_in_threadpool(transfer.read, min(remaining, _CHUNK_BYTES))
        if not chunk or revoked.is_set():
            return
        remaining -= len(chunk)
        yield chunk


class _ArtifactResponse(Response):
    """Own the descriptor and an active slot from open until the ASGI send ends."""

    def __init__(
        self,
        store: ArtifactStore,
        slots: asyncio.Semaphore,
        request: Request,
        device_id: int,
        run_id: str,
        artifact_id: str,
    ) -> None:
        super().__init__()
        self._store = store
        self._slots = slots
        self._request = request
        self._device_id = device_id
        self._run_id = run_id
        self._artifact_id = artifact_id

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self._slots.locked():
            raise HTTPException(429, "Too many active file downloads.")
        async with self._slots:
            with device_sessions(self._request).watch(self._device_id) as revoked:
                if revoked.is_set():
                    raise HTTPException(401, "Device is no longer authorized.")
                transfer = _Transfer()
                try:
                    artifact = await run_in_threadpool(
                        transfer.open, self._store, self._run_id, self._artifact_id
                    )
                    if artifact is None:
                        raise HTTPException(404, "Run artifact not found.")
                    if revoked.is_set():
                        raise HTTPException(401, "Device is no longer authorized.")
                    filename = quote(artifact.name, safe="")
                    response = StreamingResponse(
                        _chunks(transfer, artifact.size, revoked),
                        media_type=_MEDIA_TYPE,
                        headers={
                            "Content-Length": str(artifact.size),
                            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
                            "X-Content-Type-Options": "nosniff",
                            "Cache-Control": "no-store",
                        },
                    )
                    await response(scope, receive, send)
                finally:
                    transfer.close()


def register_run_artifacts(protected: APIRouter, settings: Settings) -> None:
    store = ArtifactStore(settings)
    slots = asyncio.Semaphore(_MAX_DOWNLOADS)

    @protected.get(
        "/v1/runs/{run_id}/artifacts/{artifact_id}",
        response_class=Response,
        openapi_extra={"x-max-requires-capability": "run_artifacts"},
        responses={
            200: {
                "description": "Completed run artifact",
                "content": {_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}},
            },
            404: {"description": "Run or artifact not found"},
            429: {"description": "Too many active file downloads"},
        },
    )
    async def get_run_artifact(
        request: Request,
        run_id: str,
        artifact_id: str,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> Response:
        if not is_safe_run_id(run_id) or _ARTIFACT_ID.fullmatch(artifact_id) is None:
            raise HTTPException(404, "Run artifact not found.")
        return _ArtifactResponse(store, slots, request, device_id, run_id, artifact_id)
