"""Device-authenticated activity feed route."""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from maxd.activity import ActivityIcon, ActivityKind, ActivityState
from maxd.store.activity import ActivityStore


class ActivityItemOut(BaseModel):
    """One activity timeline row: what Max did in a finished run.

    ``approval_id`` names the approval a waiting run asked for, so the
    apps can open it; every other row carries ``None``.

    ``state`` says what the row is: ``waiting`` while the approval is
    pending, then ``finished``, ``failed`` or ``interrupted`` once the run
    ends. ``approval_summary`` carries the raw approval summary without
    the English prefix in ``detail``, so the apps can format their own
    localized prefix around it; every other row carries ``None``.
    ``detail`` keeps the English sentence for older clients.
    """

    id: str
    conversation_id: str
    kind: ActivityKind
    title: str
    detail: str
    icon: ActivityIcon
    time: str
    approval_id: str | None
    state: ActivityState
    approval_summary: str | None


def register_activity(router: APIRouter, store: ActivityStore) -> None:
    """Register ``GET /v1/activity`` on the protected router."""

    @router.get("/v1/activity")
    def list_activity(
        limit: Annotated[int, Query(ge=1, le=200)],
    ) -> list[ActivityItemOut]:
        return [
            ActivityItemOut(
                id=item.id,
                conversation_id=item.conversation_id,
                kind=item.kind,
                title=item.title,
                detail=item.detail,
                icon=item.icon,
                time=item.time,
                approval_id=item.approval_id,
                state=item.state,
                approval_summary=item.approval_summary,
            )
            for item in store.list_items(limit)
        ]
