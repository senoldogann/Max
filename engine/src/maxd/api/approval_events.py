"""The approval run events, split from ``maxd.api.responses`` (task 530)
to keep that module under the line limit. The run event union there
names both."""

from typing import Literal

from pydantic import BaseModel, Field

from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalDetailKind,
    ApprovalIcon,
    ApprovalResolution,
    ApprovalTitleKey,
)
from maxd.response_model import ResponseModel


class ApprovalDetailEvent(ResponseModel):
    label: str
    value: str
    sensitive: bool = False
    kind: ApprovalDetailKind = "detail"


class ApprovalTitleArgsEvent(ResponseModel):
    """The typed values a card title may name; empty means unnamed."""

    site: str = ""
    app: str = ""
    control: str = ""
    goal: str = ""
    file: str = ""


class ApprovalRequestedEvent(ResponseModel):
    type: Literal["approval_requested"]
    approval_id: str
    category: ApprovalCategory
    #: Every applicable category, catalog order; ``category`` is the
    #: most specific one, kept for older readers.
    categories: list[ApprovalCategory] = Field(min_length=1)
    summary: str
    #: Card presentation, additive: a closed title kind plus typed
    #: arguments the apps word in the owner's language. Generic on
    #: events stored before it existed.
    title_key: ApprovalTitleKey = "generic"
    title_args: ApprovalTitleArgsEvent = ApprovalTitleArgsEvent()
    icon: ApprovalIcon = "generic"
    details: list[ApprovalDetailEvent] = []  # noqa: RUF012 - pydantic copies the default


class ApprovalResolvedEvent(BaseModel):
    type: Literal["approval_resolved"]
    approval_id: str
    status: ApprovalResolution
