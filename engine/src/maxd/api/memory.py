"""Read and edit the owner's Markdown documents over the device API."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from maxd.erase_generation import ERASE_GENERATION
from maxd.memory import IDENTITY_MAX_BYTES, MEMORY_BUDGET_BYTES, MemoryFiles
from maxd.memory.files import (
    MemoryChangedError,
    MemoryFile,
    MemorySnapshot,
    normalize_trailing_newline,
)
from maxd.memory.writer import MemoryWriter
from maxd.response_model import ResponseModel
from maxd.store.memory_passes import memory_passes_last_24h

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


class MemoryChangeOut(ResponseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor: str
    op: str
    section: str | None
    section_before: str | None
    before_text: str | None
    after_text: str | None
    source: str | None
    reason: str | None
    created_at: datetime


class MemoryPassCountOut(ResponseModel):
    """Runs of one memory pass kind in one status, last 24 hours."""

    kind: str
    status: str
    count: int


class MemoryChangesOut(ResponseModel):
    changes: list[MemoryChangeOut]
    next_before: int | None
    #: Memory passes in the last 24 h (task 836): reflection and
    #: review run counts grouped by kind and status, so a silent pass
    #: is visible. The engine always sends it; the schema default only
    #: keeps an app built against an older engine compatible.
    passes_last_24h: list[MemoryPassCountOut] = Field(default_factory=list)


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
    database_path: Path,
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

    @router.get(
        "/v1/memory-changes",
        openapi_extra={"x-max-requires-capability": "memory_changes"},
    )
    def recent_changes(
        response: Response,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        before: Annotated[int | None, Query(ge=1)] = None,
    ) -> MemoryChangesOut:
        # Read-only history of MEMORY.md (task 545): committed rows,
        # newest first, paged by the before cursor. A forgotten
        # entry's row carries no text; the app names it instead.
        response.headers.update(_PRIVATE)
        try:
            changes, next_before = writer.recent_changes(limit, before)
            passes = memory_passes_last_24h(database_path, datetime.now(UTC))
        except sqlite3.Error as error:
            raise HTTPException(500, "The changes could not be read.", headers=_PRIVATE) from error
        return MemoryChangesOut(
            changes=[MemoryChangeOut.model_validate(change) for change in changes],
            next_before=next_before,
            passes_last_24h=[
                MemoryPassCountOut(kind=one.kind, status=one.status, count=one.count)
                for one in passes
            ],
        )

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
