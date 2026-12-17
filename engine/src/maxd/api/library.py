"""Device-authenticated listing of the owner's library items (task 572).

One list covers what the engine records today: attachment rows, so the
owner's uploads (source ``you``) and the pictures Max drew (source
``max``). The ``library`` capability gates the route; the apps reach
it only when ``GET /v1/version`` lists the name, so an engine that
predates it is never asked.
"""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import ConfigDict

from maxd.library import LibraryKind, LibrarySource
from maxd.response_model import ResponseModel
from maxd.store.library import list_library


class LibraryItemOut(ResponseModel):
    """One library item: what it is, where it came from, when it landed."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: LibraryKind
    source: LibrarySource
    name: str
    content_type: str
    size: int
    created_at: str
    #: The chat the file belongs to; null when a later source has none.
    conversation_id: str | None
    #: The message that carried the file (task 914); null until claimed.
    message_id: str | None
    #: Optional metadata (task 871), null when unknown.
    chat_title: str | None = None
    width: int | None = None
    height: int | None = None
    duration_seconds: float | None = None


def register_library(router: APIRouter, database_path: Path, attachments_dir: Path) -> None:
    """Register ``GET /v1/library`` on a protected router."""

    @router.get("/v1/library", openapi_extra={"x-max-requires-capability": "library"})
    def get_library(limit: Annotated[int, Query(ge=1, le=200)]) -> list[LibraryItemOut]:
        return [
            LibraryItemOut.model_validate(item)
            for item in list_library(database_path, attachments_dir, limit)
        ]
