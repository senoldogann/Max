"""Device-authenticated inspection and decisions on pending approvals."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from maxd.api.auth import require_device_token
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.full_text import supports_full_text
from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalDetailKind,
    ApprovalIcon,
    ApprovalScope,
    ApprovalStatus,
    ApprovalTitleKey,
    DecidedCredentialKind,
    ScopeNotOfferedError,
)
from maxd.diagnostics.current import request_id_of
from maxd.response_model import ResponseModel
from maxd.schedules.models import ProofBody
from maxd.store.approval_credential import DeviceKeyRequiredError
from maxd.store.device_proof import DeviceProof, DeviceProofError

_LOG = logging.getLogger(__name__)


class ApprovalDetailOut(ResponseModel):
    model_config = ConfigDict(from_attributes=True)

    label: str
    value: str
    sensitive: bool = False
    #: ``command`` rows chunk a shell command; notifications read this,
    #: never the label (review-424-r3). Additive.
    kind: ApprovalDetailKind = "detail"


class ApprovalFullTextRowOut(ResponseModel):
    """Text the owner approves verbatim (task 361), beside ``details``
    (whose matching row keeps its excerpt); sent only to a client
    declaring ``X-Max-Capabilities: approval-full-text``."""

    model_config = ConfigDict(from_attributes=True)

    label: str
    value: str
    sensitive: bool = False


class ApprovalTitleArgsOut(ResponseModel):
    model_config = ConfigDict(from_attributes=True)

    site: str = ""
    app: str = ""
    control: str = ""
    goal: str = ""
    file: str = ""
    entry: str = ""
    username: str = ""


class ApprovalOut(ResponseModel):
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
    #: How the decision was made (task 215): ``device_proof`` when the
    #: deciding device signed it, ``bearer`` when its token alone did.
    #: Null on rows decided before it was recorded.
    decided_credential_kind: DecidedCredentialKind | None = None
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
    details: list[ApprovalDetailOut] = []  # noqa: RUF012 - pydantic copies the default
    #: Verbatim text rows (task 361); omitted unless declared, never null.
    full_text: list[ApprovalFullTextRowOut] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    #: The "Always allow this site" offer (task 246): the exact
    #: ``scheme://host`` a rule would name, null when the card carries
    #: no offer. Additive optional; listed in optional-response-fields.
    always_allow_site: str | None = None
    scope_offered: bool = False


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow: StrictBool
    #: How far an allow reaches (task 392); unoffered ``run`` is 422.
    scope: ApprovalScope = "once"
    #: The device proof an allow carries when the deciding device has
    #: an enrolled proof key (task 215). A deny never needs one, and a
    #: device with no key sends none either way: once any device has a
    #: key, a paired device without one cannot allow (task 279).
    proof: ProofBody | None = None
    #: "Always allow this site" (task 246): with an allow, store the
    #: card's per-site Web rule; a card never offered one stores nothing.
    always_allow_site: StrictBool = False


class ApprovalFilter(BaseModel):
    #: Every status to list, newest first across them all; one request
    #: replaces one per status. A single ``status=pending`` reads the
    #: same as before.
    status: list[ApprovalStatus] = ["pending"]
    limit: int = Field(default=30, ge=1, le=100)


def approval_out_for_client(out: ApprovalOut, supported: bool) -> ApprovalOut:
    """``full_text`` only for a client that declared it (task 361)."""
    return out if supported else out.model_copy(update={"full_text": None})


def register_approvals(router: APIRouter, broker: ApprovalBroker) -> None:
    @router.get("/v1/approvals")
    def list_approvals(
        query: Annotated[ApprovalFilter, Query()], request: Request
    ) -> list[ApprovalOut]:
        # full_text only for a declaring client (task 361); an older
        # app never sees it and keeps today's excerpt row.
        supported = supports_full_text(request.headers)
        return [
            approval_out_for_client(ApprovalOut.model_validate(approval), supported)
            for approval in broker.store.list(query.status, query.limit)
        ]

    @router.post("/v1/approvals/{approval_id}/decision")
    async def decide_approval(
        approval_id: str,
        body: DecisionBody,
        request: Request,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> ApprovalOut:
        proof = (
            DeviceProof(device_id, body.proof.challenge_id, body.proof.signature)
            if body.proof is not None
            else None
        )
        try:
            decided = broker.decide(
                approval_id,
                body.allow,
                device_id,
                proof,
                request_id_of(request.headers.get("x-max-request-id")),
                always_allow_site=body.always_allow_site,
                scope=body.scope,
            )
        except ScopeNotOfferedError:
            detail = {
                "code": "scope_not_offered",
                "error": "This approval did not offer allowing for the whole run.",
            }
            raise HTTPException(status_code=422, detail=detail) from None
        except DeviceKeyRequiredError:
            # Some device has a proof key, so a bearer alone no longer
            # allows: this device has none and must enroll one first.
            _LOG.info(
                "approval_decision_needs_device_key",
                extra={"approval_id": approval_id, "device_id": device_id},
            )
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "needs_device_key",
                    "error": "To approve from this device, remove it on your Mac"
                    " and pair it again with Face ID or Touch ID on.",
                },
            ) from None
        except DeviceProofError as error:
            # Every proof failure answers the same 403; the reason goes
            # only to the structured log, never to the client.
            _LOG.info(
                "approval_decision_proof_rejected",
                extra={"approval_id": approval_id, "device_id": device_id, "reason": str(error)},
            )
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "needs_device_proof",
                    "error": "Approving this action needs proof on this device.",
                },
            ) from None
        if decided is None:
            raise HTTPException(409, detail="This approval is no longer pending.")
        return approval_out_for_client(
            ApprovalOut.model_validate(decided), supports_full_text(request.headers)
        )
