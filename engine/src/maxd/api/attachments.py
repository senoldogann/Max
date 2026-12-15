"""Device-authenticated upload, read and delete routes for attachments.

The shape follows the reports intake: the client picks the id, so a retry
after a lost response is idempotent (201 create, 200 repeat, 409 other bytes
under the same id). The body is streamed to a temporary file and hashed as it
arrives, so ``Content-Length`` is never trusted and an oversized body is
refused without being read to the end (docs/composer-attachments.md, "Data").
"""

import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from maxd.api.auth import require_device_token
from maxd.attachments.limits import MAX_UPLOAD_BYTES
from maxd.attachments.names import InvalidName, decode_header_name, encode_header_name
from maxd.attachments.prepare import ImageTooLarge, TooLarge, TooManyPages, prepare
from maxd.attachments.sniff import UnsupportedAttachment
from maxd.store.attachment_files import StagedUpload, UploadTooLarge
from maxd.store.attachments import (
    AttachmentCapacity,
    AttachmentRateLimited,
    AttachmentStore,
    ConversationMissing,
)

#: The header naming the chat an upload belongs to, and the one naming the file.
CONVERSATION_HEADER = "x-max-conversation-id"
FILENAME_HEADER = "x-max-filename"

_INVALID_ID = "Invalid attachment id."
_NOT_FOUND = "attachment not found"
_RATE_LIMIT = "Too many attachments. Try again later."
_CLAIMED = "A message already uses this attachment."
_LOG = logging.getLogger(__name__)


def _attachment_key(raw: str) -> UUID:
    try:
        key = UUID(raw)
    except ValueError:
        raise HTTPException(422, _INVALID_ID) from None
    if key.version != 4:
        raise HTTPException(422, _INVALID_ID)
    return key


def _conversation_id(request: Request) -> str:
    value = request.headers.get(CONVERSATION_HEADER)
    if not value:
        raise HTTPException(422, "X-Max-Conversation-Id is required.")
    return value


def _name(request: Request) -> str:
    try:
        return decode_header_name(request.headers.get(FILENAME_HEADER))
    except InvalidName as error:
        raise HTTPException(422, str(error)) from None


def _capacity_error(error: AttachmentCapacity) -> HTTPException:
    return HTTPException(507, {"stored_bytes": error.stored_bytes, "limit_bytes": error.limit})


async def _staged_body(request: Request, upload: StagedUpload) -> bytes:
    """Stream the request body into ``upload`` and return the bytes read back."""
    try:
        async for chunk in request.stream():
            if chunk:
                await run_in_threadpool(upload.write, chunk)
        return await run_in_threadpool(upload.finish)
    except UploadTooLarge as error:
        raise HTTPException(
            413, {"code": "attachment_too_large", "limit_bytes": error.limit}
        ) from None
    except ClientDisconnect:
        raise HTTPException(400, "Attachment upload stopped.") from None


def _refused(error: Exception) -> HTTPException:
    """The one 4xx each validation failure answers."""
    match error:
        case TooLarge(limit_bytes=limit):
            return HTTPException(413, {"code": "attachment_too_large", "limit_bytes": limit})
        case TooManyPages(pages=pages, limit=limit):
            return HTTPException(
                413,
                {
                    "code": "attachment_too_many_pages",
                    "pages": pages,
                    "limit_pages": limit,
                },
            )
        case ImageTooLarge(width=width, height=height, limit=limit):
            return HTTPException(
                413,
                {
                    "code": "attachment_image_too_large",
                    "limit_pixels": limit,
                    "width": width,
                    "height": height,
                },
            )
        case UnsupportedAttachment():
            # Coded like the send refusals (task 672): the drain
            # reads the code, never the sentence.
            return HTTPException(422, {"code": "unsupported_type", "error": str(error)})
        case _:
            return HTTPException(422, str(error))


def _download(record_name: str, media_type: str, data: bytes) -> Response:
    encoded = encode_header_name(record_name)
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
        },
    )


async def _store_upload(
    store: AttachmentStore, request: Request, attachment_id: str, device_id: int
) -> Response:
    """Admit, stream, validate and store one upload; the PUT route's whole job."""
    # No declared body: FastAPI would read it before the dependencies.
    key = _attachment_key(attachment_id)
    conversation_id = _conversation_id(request)
    name = _name(request)
    try:
        await run_in_threadpool(
            store.admit, str(key), conversation_id, device_id, datetime.now(UTC)
        )
    except ConversationMissing:
        raise HTTPException(404, "conversation not found") from None
    except AttachmentRateLimited:
        raise HTTPException(429, _RATE_LIMIT) from None
    except AttachmentCapacity as error:
        raise _capacity_error(error) from None
    upload = StagedUpload(store.root, MAX_UPLOAD_BYTES)
    try:
        raw = await _staged_body(request, upload)
    finally:
        upload.discard()
    try:
        prepared = await run_in_threadpool(
            prepare, str(key), conversation_id, name, raw, upload.sha256
        )
    except (UnsupportedAttachment, TooLarge, TooManyPages, ImageTooLarge) as error:
        raise _refused(error) from None
    try:
        result = await run_in_threadpool(store.create, prepared, datetime.now(UTC))
    except AttachmentCapacity as error:
        raise _capacity_error(error) from None
    except ConversationMissing:
        raise HTTPException(404, "conversation not found") from None
    if result == "conflict":
        return Response(status_code=409)
    if result == "created":
        _LOG.info(
            "attachment_received",
            extra={
                "attachment_id": str(key),
                "kind": prepared.kind,
                "byte_size": len(prepared.data),
            },
        )
    return JSONResponse({"id": str(key)}, status_code=201 if result == "created" else 200)


def register_attachments(router: APIRouter, store: AttachmentStore) -> None:
    """Register the upload, read and delete routes on a protected router."""

    @router.put("/v1/attachments/{attachment_id}", status_code=201)
    async def put_attachment(
        request: Request,
        attachment_id: str,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> Response:
        return await _store_upload(store, request, attachment_id, device_id)

    @router.get("/v1/attachments/{attachment_id}")
    def get_attachment(attachment_id: str) -> Response:
        record = store.get(attachment_id)
        if record is None:
            raise HTTPException(404, _NOT_FOUND)
        try:
            data = store.path(record.id).read_bytes()
        except FileNotFoundError:
            raise HTTPException(404, _NOT_FOUND) from None
        return _download(record.name, record.media_type, data)

    @router.delete(
        "/v1/attachments/{attachment_id}",
        status_code=204,
        responses={
            404: {"description": "No attachment has this id."},
            409: {"description": "A message already uses this attachment."},
        },
    )
    def delete_attachment(attachment_id: str) -> Response:
        result = store.delete(attachment_id)
        if result == "missing":
            raise HTTPException(404, _NOT_FOUND)
        if result == "claimed":
            raise HTTPException(409, _CLAIMED)
        return Response(status_code=204)
