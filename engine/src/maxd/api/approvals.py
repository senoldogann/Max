"""Device-authenticated inspection and decisions on pending approvals."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from maxd.api.auth import require_device_token
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalIcon,
    ApprovalStatus,
    ApprovalTitleKey,
)


class ApprovalDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    label: str
    value: str
    sensitive: bool = False


class ApprovalTitleArgsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    site: str = ""
    app: str = ""
    control: str = ""
    goal: str = ""
    file: str = ""


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    tool: str
    category: ApprovalCategory
    #: Every applicable category, catalog order; ``category`` is the
    #: most specific one, kept for older readers.
    categories: list[ApprovalCategory] = Field(min_length=1)
    summary: str
    status: ApprovalStatus
    created_at: str
    decided_at: str | None
    decided_by_device: int | None
    #: The run's conversation and its display title, and the schedule when
    #: the run came from one, so the apps can say which chat or scheduled
    #: job an approval belongs to. Null on rows decided before the list
    #: joined them in.
    conversation_id: str | None = None
    conversation_title: str | None = None
    schedule_id: str | None = None
    #: The card presentation: a closed title kind plus typed arguments
    #: the apps word in the owner's language, an icon kind and the
    #: detail rows. Additive; older apps keep reading the summary.
    title_key: ApprovalTitleKey = "generic"
    title_args: ApprovalTitleArgsOut = ApprovalTitleArgsOut()
    icon: ApprovalIcon = "generic"
    details: list[ApprovalDetailOut] = []


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow: StrictBool


class ApprovalFilter(BaseModel):
    #: Every status to list, newest first across them all; one request
    #: replaces one per status. A single ``status=pending`` reads the
    #: same as before.
    status: list[ApprovalStatus] = ["pending"]
    limit: int = Field(default=30, ge=1, le=100)


def register_approvals(router: APIRouter, broker: ApprovalBroker) -> None:
    @router.get("/v1/approvals")
    def list_approvals(query: Annotated[ApprovalFilter, Query()]) -> list[ApprovalOut]:
        return [
            ApprovalOut.model_validate(approval)
            for approval in broker.store.list(query.status, query.limit)
        ]

    @router.post("/v1/approvals/{approval_id}/decision")
    async def decide_approval(
        approval_id: str,
        body: DecisionBody,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> ApprovalOut:
        decided = broker.decide(approval_id, body.allow, device_id)
        if decided is None:
            raise HTTPException(409, detail="This approval is no longer pending.")
        return ApprovalOut.model_validate(decided)
