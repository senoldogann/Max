"""Device-authenticated secret cards: list, save to the vault, cancel.

The save body carries the value the owner typed. It is parsed by hand
with a size cap, like the pairing exchange, so a validation error can
never echo it; it is held as a ``SecretStr`` so no repr or log line
can carry it; and it leaves this module only into the broker's vault
seam. Answers never contain it.
"""

import logging
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from maxd.api.auth import require_device_token
from maxd.approvals.types import DecidedCredentialKind
from maxd.json_types import JsonObject
from maxd.response_model import ResponseModel
from maxd.schedules.models import ProofBody
from maxd.secret_requests.broker import SecretBroker
from maxd.secret_requests.types import (
    MAX_SECRET_VALUE,
    SecretKind,
    SecretRequestStatus,
)
from maxd.secret_requests.vault_seam import SecretVaultUnavailable
from maxd.store.approval_credential import DeviceKeyRequiredError
from maxd.store.device_proof import DeviceProof, DeviceProofError

_LOG = logging.getLogger(__name__)

#: The save body cap: the longest value plus its proof, with room to spare.
_MAX_SAVE_BYTES = 16 * 1024


class SecretRequestOut(ResponseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    label: str
    reason: str
    site: str
    kind: SecretKind
    status: SecretRequestStatus
    #: The vault entry ref once saved; null while pending and after a
    #: cancel or expiry. The value itself is never in an answer.
    entry_ref: str | None
    created_at: str
    decided_at: str | None
    decided_by_device: int | None
    decided_credential_kind: DecidedCredentialKind | None = None
    conversation_id: str | None = None


class SecretSaveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The value the owner typed into the card. ``SecretStr`` keeps it
    #: out of every repr; it is read once, into the vault seam.
    value: SecretStr = Field(min_length=1, max_length=MAX_SECRET_VALUE)
    #: The device proof a save carries when the saving device has an
    #: enrolled proof key, exactly as an approval allow does. A device
    #: with no key sends none; once any device has a key, a paired
    #: device without one cannot save.
    proof: ProofBody | None = None


class SecretRequestFilter(BaseModel):
    status: list[SecretRequestStatus] = ["pending"]
    limit: int = Field(default=30, ge=1, le=100)


async def _save_body(request: Request) -> SecretSaveBody:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > _MAX_SAVE_BYTES:
            raise HTTPException(status_code=413, detail="Secret request is too large.")
        data.extend(chunk)
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if (
        not media_type
        or media_type == "application/json"
        or (media_type.startswith("application/") and media_type.endswith("+json"))
    ):
        try:
            return SecretSaveBody.model_validate_json(data)
        except ValidationError:
            pass
    # Never echo the value in a validation error.
    raise HTTPException(status_code=422, detail="A secret value is required.")


def _save_body_schema() -> JsonObject:
    """The save body using root component refs, not local ``$defs``."""
    schema = SecretSaveBody.model_json_schema(ref_template="#/components/schemas/{model}")
    schema.pop("$defs", None)
    return cast(JsonObject, schema)


def register_secret_requests(router: APIRouter, broker: SecretBroker) -> None:
    @router.get("/v1/secret-requests")
    def list_secret_requests(
        query: Annotated[SecretRequestFilter, Query()],
    ) -> list[SecretRequestOut]:
        return [
            SecretRequestOut.model_validate(row)
            for row in broker.store.list(query.status, query.limit)
        ]

    @router.post(
        "/v1/secret-requests/{request_id}/save",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": _save_body_schema()}},
            }
        },
        responses={
            413: {"description": "Body exceeds 16384 bytes."},
            422: {"description": "Invalid secret input."},
        },
    )
    async def save_secret(
        request_id: str,
        request: Request,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> SecretRequestOut:
        body = await _save_body(request)
        proof = (
            DeviceProof(device_id, body.proof.challenge_id, body.proof.signature)
            if body.proof is not None
            else None
        )
        try:
            saved = await broker.save(request_id, body.value.get_secret_value(), device_id, proof)
        except DeviceKeyRequiredError:
            _LOG.info(
                "secret_save_needs_device_key",
                extra={"request_id": request_id, "device_id": device_id},
            )
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "needs_device_key",
                    "error": "To save from this device, remove it on your Mac"
                    " and pair it again with Face ID or Touch ID on.",
                },
            ) from None
        except DeviceProofError as error:
            # Every proof failure answers the same 403; the reason goes
            # only to the structured log, never to the client.
            _LOG.info(
                "secret_save_proof_rejected",
                extra={"request_id": request_id, "device_id": device_id, "reason": str(error)},
            )
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "needs_device_proof",
                    "error": "Saving this secret needs proof on this device.",
                },
            ) from None
        except SecretVaultUnavailable:
            # The vault helper is not wired yet (tasks 309/310), or it
            # refused: nothing was stored and the card stays pending.
            _LOG.info("secret_save_vault_unavailable", extra={"request_id": request_id})
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "vault_unavailable",
                    "error": "The vault on your Mac cannot take this yet.",
                },
            ) from None
        if saved is None:
            raise HTTPException(409, detail="This secret request is no longer pending.")
        return SecretRequestOut.model_validate(saved)

    @router.post("/v1/secret-requests/{request_id}/cancel")
    async def cancel_secret(
        request_id: str,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> SecretRequestOut:
        cancelled = broker.cancel(request_id, device_id)
        if cancelled is None:
            raise HTTPException(409, detail="This secret request is no longer pending.")
        return SecretRequestOut.model_validate(cancelled)
