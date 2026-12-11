"""Durable approval and event types shared by the store and the wire."""

from dataclasses import dataclass
from typing import Literal, cast

from maxd.json_types import JsonObject

type ApprovalCategory = Literal["payment", "send", "delete", "system_settings"]
type ApprovalResolution = Literal["allowed", "denied", "expired"]
type ApprovalStatus = Literal["pending", "allowed", "denied", "expired"]


@dataclass(frozen=True, slots=True)
class ApprovalRequested:
    approval_id: str
    category: ApprovalCategory
    summary: str


@dataclass(frozen=True, slots=True)
class ApprovalResolved:
    approval_id: str
    status: ApprovalResolution


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    run_id: str
    tool: str
    category: ApprovalCategory
    summary: str
    target: JsonObject


@dataclass(frozen=True, slots=True)
class Approval:
    id: str
    run_id: str
    tool: str
    category: ApprovalCategory
    summary: str
    status: ApprovalStatus
    created_at: str
    decided_at: str | None
    decided_by_device: int | None
    #: The run's conversation and its display title, and the schedule when
    #: the run came from one, so the apps can say which chat or scheduled
    #: job an approval belongs to. None on rows read before the list
    #: joined them in.
    conversation_id: str | None = None
    conversation_title: str | None = None
    schedule_id: str | None = None


def category_of(raw: object) -> ApprovalCategory:
    match raw:
        case "payment" | "send" | "delete" | "system_settings":
            return cast(ApprovalCategory, raw)
        case _:
            raise ValueError("Unknown approval category.")


def resolution_of(raw: object) -> ApprovalResolution:
    match raw:
        case "allowed" | "denied" | "expired":
            return cast(ApprovalResolution, raw)
        case _:
            raise ValueError("Unknown approval resolution.")
