"""Read and edit the owner's Markdown documents over the device API."""

import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from maxd.memory import MEMORY_BUDGET_BYTES, MemoryFiles
from maxd.memory.files import (
    MemoryChangedError,
    MemoryFile,
    MemorySnapshot,
    normalize_trailing_newline,
)

_LOG = logging.getLogger(__name__)
_MAX_DOCUMENT_BYTES = 64 * 1024
_PRIVATE = {"Cache-Control": "no-store"}


class MemoryDocumentOut(BaseModel):
    file: MemoryFile
    content: str
    sha256: str
    bytes: int
    budget_bytes: int | None
    updated_at: datetime


class EditMemoryDocument(BaseModel):
    content: str
    base_sha256: str


def _document(file: MemoryFile, snapshot: MemorySnapshot) -> MemoryDocumentOut:
    return MemoryDocumentOut(
        file=file,
        content=snapshot.data.decode("utf-8"),
        sha256=snapshot.sha256,
        bytes=len(snapshot.data),
        budget_bytes=MEMORY_BUDGET_BYTES if file == "memory" else None,
        updated_at=snapshot.updated_at,
    )


def _validate(file: MemoryFile, content: str) -> None:
    try:
        submitted = len(content.encode("utf-8"))
        normalized = len(normalize_trailing_newline(content).encode("utf-8"))
    except UnicodeEncodeError as error:
        raise HTTPException(422, "Use valid UTF-8 text.", headers=_PRIVATE) from error
    if max(submitted, normalized) > _MAX_DOCUMENT_BYTES:
        raise HTTPException(413, "The file must be at most 64 KB.", headers=_PRIVATE)
    if file in ("identity", "soul") and not content.strip():
        name = "IDENTITY.md" if file == "identity" else "SOUL.md"
        raise HTTPException(422, f"{name} cannot be empty.", headers=_PRIVATE)


def register_memory(router: APIRouter, files: MemoryFiles) -> None:
    @router.get("/v1/memory/{file}")
    async def read_memory(file: MemoryFile, response: Response) -> MemoryDocumentOut:
        response.headers.update(_PRIVATE)
        try:
            return _document(file, files.snapshot(file))
        except (OSError, UnicodeDecodeError) as error:
            raise HTTPException(500, "The file could not be read.", headers=_PRIVATE) from error

    @router.put("/v1/memory/{file}")
    async def write_memory(
        file: MemoryFile, edit: EditMemoryDocument, response: Response
    ) -> MemoryDocumentOut:
        response.headers.update(_PRIVATE)
        _validate(file, edit.content)
        try:
            # Synchronous file I/O with no yield serializes this small commit
            # with Max's memory tools on the daemon's event loop.
            document = _document(file, files.write_if_current(file, edit.content, edit.base_sha256))
        except MemoryChangedError as error:
            raise HTTPException(409, {"sha256": error.current_sha256}, headers=_PRIVATE) from error
        except (OSError, UnicodeDecodeError) as error:
            raise HTTPException(500, "The file could not be saved.", headers=_PRIVATE) from error
        _LOG.info("owner_memory_edited", extra={"file": file, "bytes": document.bytes})
        return document
