"""Device-authenticated finished scheduled work."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from maxd.store.feed import FeedStatus, FeedTitleKind, list_feed


class FeedItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    schedule_id: str
    title: str
    title_kind: FeedTitleKind
    summary: str
    status: FeedStatus
    finished_at: str
    conversation_id: str


def register_feed(router: APIRouter, database_path: Path) -> None:
    @router.get("/v1/feed")
    def feed(limit: Annotated[int, Query(ge=1, le=200)]) -> list[FeedItemOut]:
        return [FeedItemOut.model_validate(item) for item in list_feed(database_path, limit)]
