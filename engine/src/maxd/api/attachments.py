"""Device-authenticated upload, read and delete routes for attachments.

The shape follows the reports intake: the client picks the id, so a retry
after a lost response is idempotent (201 create, 200 repeat, 409 other bytes
under the same id). The body is streamed to a temporary file and hashed as it
arrives, so ``Content-Length`` is never trusted and an oversized body is
refused without being read to the end (docs/composer-attachments.md, "Data").
A video stays on disk through validation, storage and download: it is
sniffed from its first bytes, renamed into place and streamed back, never
held whole in memory at its 200 MiB limit.
"""

import logging
import os
import stat
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from maxd.api.auth import require_device_token
from maxd.attachments.limits import MAX_UPLOAD_BYTES
from maxd.attachments.names import InvalidName, decode_header_name, encode_header_name
from maxd.attachments.prepare import ImageTooLarge, TooLarge, TooManyPages, prepare_staged
from maxd.attachments.sniff import UnsupportedAttachment
from maxd.attachments.thumbnails import (
    ImageTooLargeToDecode,
    NotAnImage,
    ThumbnailSourceGone,
    thumbnail,
)
from maxd.json_types import JsonObject
from maxd.store.attachment_files import StagedUpload, UploadSlot, UploadTooLarge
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
_BINARY_SCHEMA: JsonObject = {"type": "string", "format": "binary"}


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


#: Staged bytes between quota checks while a body streams: often
#: enough that a parallel burst overshoots the quota by about this
#: much per upload, seldom enough not to query per network chunk.
_QUOTA_CHECK_BYTES = 1024 * 1024


async def _stream_body(
    store: AttachmentStore, request: Request, upload: StagedUpload, slot: UploadSlot
) -> None:
    """Stream the request body into ``upload``, hashing as it arrives.

    The body is never read back here: validation decides from the staged
    file's head and size what may be read whole (a bounded kind) and what
    stays on disk (a video). Each chunk counts against the quota as it
    arrives (task 646): staged bytes beside stored ones, checked every
    ``_QUOTA_CHECK_BYTES``, so parallel uploads are stopped at the
    quota instead of after each has staged a whole video.
    """
    checked_at = 0
    try:
        async for chunk in request.stream():
            if chunk:
                slot.add(len(chunk))
                await run_in_threadpool(upload.write, chunk)
                if upload.byte_size - checked_at >= _QUOTA_CHECK_BYTES:
                    checked_at = upload.byte_size
                    await run_in_threadpool(store.require_staged_within_quota, slot)
    except AttachmentCapacity as error:
        raise _capacity_error(error) from None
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


def _download(store: AttachmentStore, record_id: str, name: str, media_type: str) -> Response:
    """The stored file streamed from disk, with its stored type.

    ``FileResponse`` sends the file in chunks with a content length and
    answers ``Range`` requests, so downloading a 200 MiB video holds
    neither the whole file in memory nor the connection for a re-read
    after a drop. A row whose file is gone answers 404, as before.
    """
    path = store.path(record_id)
    try:
        stat_result = os.stat(path)
    except FileNotFoundError:
        raise HTTPException(404, _NOT_FOUND) from None
    if not stat.S_ISREG(stat_result.st_mode):
        raise HTTPException(404, _NOT_FOUND)
    encoded = encode_header_name(name)
    return FileResponse(
        path,
        media_type=media_type,
        stat_result=stat_result,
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
        slot = await run_in_threadpool(
            store.admit, str(key), conversation_id, device_id, datetime.now(UTC)
        )
    except ConversationMissing:
        raise HTTPException(404, "conversation not found") from None
    except AttachmentRateLimited:
        raise HTTPException(429, _RATE_LIMIT) from None
    except AttachmentCapacity as error:
        raise _capacity_error(error) from None
    # The slot is held until the upload settles, whatever the outcome:
    # closing returns the device's concurrency place and takes these
    # bytes out of the staged total the quota counts (task 646).
    try:
        return await _stream_and_store(store, request, key, conversation_id, name, slot)
    finally:
        slot.close()


async def _stream_and_store(
    store: AttachmentStore,
    request: Request,
    key: UUID,
    conversation_id: str,
    name: str,
    slot: UploadSlot,
) -> Response:
    """Stream, validate and store one admitted upload."""
    upload = StagedUpload(store.root, MAX_UPLOAD_BYTES)
    try:
        await _stream_body(store, request, upload, slot)
        try:
            prepared = await run_in_threadpool(
                prepare_staged, str(key), conversation_id, name, upload
            )
        except (UnsupportedAttachment, TooLarge, TooManyPages, ImageTooLarge) as error:
            raise _refused(error) from None
        try:
            result = await run_in_threadpool(store.create, prepared, datetime.now(UTC))
        except AttachmentCapacity as error:
            raise _capacity_error(error) from None
        except ConversationMissing:
            raise HTTPException(404, "conversation not found") from None
        finally:
            # The store renames or unlinks a video's staged file; this
            # only sweeps up when it never got the chance.
            if prepared.staged_path is not None:
                prepared.staged_path.unlink(missing_ok=True)
    finally:
        upload.discard()
    if result == "conflict":
        return Response(status_code=409)
    if result == "created":
        _LOG.info(
            "attachment_received",
            extra={
                "attachment_id": str(key),
                "kind": prepared.kind,
                "byte_size": prepared.byte_size,
            },
        )
    return JSONResponse({"id": str(key)}, status_code=201 if result == "created" else 200)


def register_attachments(router: APIRouter, store: AttachmentStore) -> None:
    """Register the upload, read and delete routes on a protected router."""

    @router.put(
        "/v1/attachments/{attachment_id}",
        status_code=201,
        responses={
            200: {
                "description": "The same bytes are already stored under this id.",
                "content": {"application/json": {"schema": {}}},
            },
        },
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"*/*": {"schema": _BINARY_SCHEMA}},
            }
        },
    )
    async def put_attachment(
        request: Request,
        attachment_id: str,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> Response:
        return await _store_upload(store, request, attachment_id, device_id)

    @router.get(
        "/v1/attachments/{attachment_id}",
        response_class=Response,
        responses={
            200: {
                "description": "The stored bytes with their stored media type.",
                "content": {"*/*": {"schema": _BINARY_SCHEMA}},
            },
        },
    )
    def get_attachment(attachment_id: str) -> Response:
        record = store.get(attachment_id)
        if record is None:
            raise HTTPException(404, _NOT_FOUND)
        return _download(store, record.id, record.name, record.media_type)

    @router.get(
        "/v1/attachments/{attachment_id}/thumbnail",
        response_class=Response,
        responses={
            200: {
                "description": "The image downscaled to the asked size, as JPEG.",
                "content": {"image/jpeg": {"schema": _BINARY_SCHEMA}},
            },
            404: {"description": "No attachment has this id, or its file is gone."},
            413: {"description": "The image header claims more pixels than allowed."},
            415: {"description": "The attachment is not an image."},
        },
    )
    def get_thumbnail(attachment_id: str, size: Literal["small", "medium"] = "small") -> Response:
        record = store.get(attachment_id)
        if record is None:
            raise HTTPException(404, _NOT_FOUND)
        try:
            path = thumbnail(store.root, record, size)
        except NotAnImage:
            raise HTTPException(415, "This attachment has no thumbnail.") from None
        except ImageTooLargeToDecode:
            raise HTTPException(413, "This image is too large to thumbnail.") from None
        except ThumbnailSourceGone:
            raise HTTPException(404, _NOT_FOUND) from None
        return FileResponse(
            path,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "private, max-age=86400",
                "X-Content-Type-Options": "nosniff",
            },
        )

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
