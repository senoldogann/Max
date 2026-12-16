"""The approval run events and the pre-card refusal, split from
``maxd.api.responses`` (task 530) to keep that module under the line
limit. The run event union there names them."""

from typing import Literal

from pydantic import BaseModel, Field

from maxd.api.approvals import ApprovalFullTextRowOut
from maxd.api.diagnostic_codes import RefusalReason
from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalDetailKind,
    ApprovalIcon,
    ApprovalResolution,
    ApprovalTitleKey,
)
from maxd.response_model import ResponseModel
from maxd.step_refused import DisplayRefusalCategory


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
    entry: str = ""
    username: str = ""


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
    full_text: list[ApprovalFullTextRowOut] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    #: The "Always allow this site" offer, as on ApprovalOut.
    always_allow_site: str | None = None
    #: "Allow for this run" offered (task 392); apps send scope only then.
    scope_offered: bool = False
    ask_reason: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ApprovalResolvedEvent(BaseModel):
    type: Literal["approval_resolved"]
    approval_id: str
    status: ApprovalResolution


class StepRefusedEvent(ResponseModel):
    """One step refused before any approval card (task 387).

    ``reason`` is a closed set the apps read openly, so a newer
    engine's value decodes as unknown there; an older app skips the
    whole event type, which is how this member joins the union
    without an API version bump. Categories and card keys only: no
    page text, path or typed value rides in it.
    """

    type: Literal["step_refused"]
    tool: str
    reason: RefusalReason
    categories: list[DisplayRefusalCategory]
    title_key: ApprovalTitleKey = "generic"
    title_args: ApprovalTitleArgsEvent = ApprovalTitleArgsEvent()
