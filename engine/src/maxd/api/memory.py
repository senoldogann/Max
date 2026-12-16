"""Read and edit the owner's Markdown documents over the device API."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from maxd.erase_generation import ERASE_GENERATION
from maxd.memory import IDENTITY_MAX_BYTES, MEMORY_BUDGET_BYTES, MemoryFiles
from maxd.memory.files import (
    MemoryChangedError,
    MemoryFile,
    MemorySnapshot,
    normalize_trailing_newline,
)
from maxd.memory.writer import MemoryWriter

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
    if file == "identity" and max(submitted, normalized) > IDENTITY_MAX_BYTES:
        # IDENTITY.md rides in every prompt, so it has its own cap (review-423).
        raise HTTPException(413, "IDENTITY.md must be at most 8 KB.", headers=_PRIVATE)
    if file in ("identity", "soul") and not content.strip():
        name = "IDENTITY.md" if file == "identity" else "SOUL.md"
        raise HTTPException(422, f"{name} cannot be empty.", headers=_PRIVATE)


def register_memory(
    router: APIRouter,
    files: MemoryFiles,
    writer: MemoryWriter,
    on_memory_saved: Callable[[int], None] | None,
) -> None:
    # The one writer the app built over the real database path; a
    # second writer on a hard-coded file name would split history.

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
            # The owner save runs on a worker thread through the one write
            # path: backup, a text-less owner_save history row, atomic
            # replace, commit. The loop never waits on the disk or store.
            # Taken on arrival: a save queued behind an owner erase is
            # refused, even when its base matches the reseeded template.
            read_at = ERASE_GENERATION.current()
            saved = await asyncio.to_thread(
                writer.owner_save, file, edit.content, edit.base_sha256, read_at
            )
            document = _document(file, saved)
        except MemoryChangedError as error:
            raise HTTPException(409, {"sha256": error.current_sha256}, headers=_PRIVATE) from error
        except (OSError, UnicodeDecodeError, sqlite3.Error) as error:
            raise HTTPException(500, "The file could not be saved.", headers=_PRIVATE) from error
        _LOG.info("owner_memory_edited", extra={"file": file, "bytes": document.bytes})
        if file == "memory" and on_memory_saved is not None:
            # On the loop, after the save committed: an oversized owner
            # save schedules the tidy recheck itself (task 779) instead
            # of waiting for the next agent append. A listener failure
            # never fails the save that already landed.
            try:
                on_memory_saved(document.bytes)
            except Exception as error:
                _LOG.warning(
                    "owner_memory_saved_notification_failed",
                    extra={"error": type(error).__name__},
                )
        return document
