"""Device-authenticated list of everything that waits on the owner (task 334).

The route is additive and reads only the store. It sits behind the
``needs_you`` version feature and is listed in MaxKit's guarded-routes.json,
so an engine that predates it is never probed with a 404.
"""

from pathlib import Path

from fastapi import APIRouter

from maxd.needs_you import NeedsYouKind, read_needs_you
from maxd.response_model import ResponseModel


class NeedsYouItemOut(ResponseModel):
    """One row of the list; ``title`` is shown under the kind's own sentence."""

    id: str
    kind: NeedsYouKind
    run_id: str
    conversation_id: str
    title: str
    #: ISO 8601 UTC; the rows are sorted by it, oldest first.
    since: str


class NeedsYouOut(ResponseModel):
    """The list and its length, which is also the app badge."""

    count: int
    items: list[NeedsYouItemOut]


def register_needs_you(router: APIRouter, database_path: Path) -> None:
    """Register ``GET /v1/needs-you`` on a protected router."""

    @router.get("/v1/needs-you", openapi_extra={"x-max-requires-capability": "needs_you"})
    def needs_you() -> NeedsYouOut:
        listed = read_needs_you(database_path)
        return NeedsYouOut(
            count=listed.count,
            items=[
                NeedsYouItemOut(
                    id=item.id,
                    kind=item.kind,
                    run_id=item.run_id,
                    conversation_id=item.conversation_id,
                    title=item.title,
                    since=item.since,
                )
                for item in listed.items
            ],
        )
