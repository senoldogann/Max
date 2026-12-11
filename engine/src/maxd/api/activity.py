"""Device-authenticated activity feed route."""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from maxd.activity import (
    ActivityActionKind,
    ActivityIcon,
    ActivityKind,
    ActivityState,
    ActivityTitleKind,
)
from maxd.run_error_detail import RunErrorDetail, error_detail
from maxd.store.activity import ActivityStore
from maxd.store.conversations import EngineTitleKind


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

    ``title_kind`` says what ``title`` is: the run's prompt, or one of
    the engine's own fallbacks (``scheduled`` and ``chat`` when no prompt
    is left, ``restarted`` when a restart cut the run short,
    ``memory_tidy`` for the memory tidy run). The apps format the
    fallbacks from their catalog; ``title`` keeps the English text for
    older clients.

    ``actions`` says what Max did, one kind per kind of tool the run used,
    in the order it used them; the apps localize the kinds, so no raw tool
    id reaches the screen. It is empty for a waiting, failed or
    interrupted row. ``detail`` keeps the raw tool ids for older clients.
    """

    id: str
    conversation_id: str
    kind: ActivityKind
    title: str
    title_kind: ActivityTitleKind
    detail: str
    icon: ActivityIcon
    time: str
    approval_id: str | None
    state: ActivityState
    approval_summary: str | None
    error_code: str | None
    error_detail: RunErrorDetail | None
    engine_title_kind: EngineTitleKind | None
    actions: list[ActivityActionKind]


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
                title_kind=item.title_kind,
                detail=item.detail,
                icon=item.icon,
                time=item.time,
                approval_id=item.approval_id,
                state=item.state,
                approval_summary=item.approval_summary,
                error_code=item.error_code,
                error_detail=error_detail(item.error_code, item.detail)
                if item.error_code
                else None,
                engine_title_kind=item.engine_title_kind,
                actions=list(item.actions),
            )
            for item in store.list_items(limit)
        ]
