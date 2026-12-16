"""Device-authenticated APNs push token registration and proof-key enrollment."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StringConstraints

from maxd.api.auth import require_device_token, require_local_device
from maxd.pairing.sessions import Device
from maxd.settings import PushEnvironment
from maxd.store import DeviceTokenStore
from maxd.store.device_proof import decode_proof_public_key
from maxd.store.live_activity_tokens import LiveActivityTokenStore

_LOG = logging.getLogger(__name__)

#: APNs device tokens vary in length; Apple asks for even-length hex, 32 to 100 bytes.
_HEX_TOKEN = StringConstraints(pattern=r"^(?:[0-9a-fA-F]{2}){32,100}$")


class PushTokenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: Annotated[str, _HEX_TOKEN]
    environment: PushEnvironment


class ProofKeyBody(BaseModel):
    """The Mac's enrolled proof key: P-256 SPKI, base64url without padding."""

    model_config = ConfigDict(extra="forbid")

    proof_public_key: str


class ProofKeyOut(BaseModel):
    """The enrollment receipt; the key itself is never echoed back."""

    ok: bool


def register_push_token(router: APIRouter, tokens: DeviceTokenStore) -> None:
    @router.put("/v1/devices/me/push-token", status_code=204)
    def put_push_token(
        body: PushTokenBody,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> Response:
        """Store the calling device's APNs token; only that row changes."""
        if not tokens.set_push_token(device_id, body.token.lower(), body.environment):
            raise HTTPException(404, detail="This device is no longer active.")
        return Response(status_code=204)


def register_live_activity_tokens(router: APIRouter, tokens: LiveActivityTokenStore) -> None:
    """Mount the Live Activity token uploads (204, no body); the app calls
    them only when ``/v1/version`` lists ``live_activity``."""

    @router.put("/v1/devices/me/live-activity-start-token", status_code=204)
    def put_start_token(
        body: PushTokenBody,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> Response:
        if not tokens.set_start_token(device_id, body.token.lower(), body.environment):
            raise HTTPException(404, detail="This device is no longer active.")
        return Response(status_code=204)

    @router.delete("/v1/devices/me/live-activity-start-token", status_code=204)
    def delete_start_token(
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> Response:
        """The app says it has no start token now (activities switched off)."""
        if not tokens.clear_start_token(device_id):
            raise HTTPException(404, detail="This device is no longer active.")
        return Response(status_code=204)

    @router.put("/v1/runs/{run_id}/live-activity-token", status_code=204)
    def put_activity_token(
        run_id: str,
        body: PushTokenBody,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> Response:
        if not tokens.set_activity_token(device_id, run_id, body.token.lower(), body.environment):
            raise HTTPException(404, detail="No such run for this device.")
        return Response(status_code=204)


def register_proof_key(router: APIRouter, tokens: DeviceTokenStore) -> None:
    """Mount the local-owner proof-key enrollment route.

    Only the local device (``docs/device-proof.md`` section 2) can call
    it: a paired device is refused before any write, so a stolen bearer
    can never enroll an attacker's key.
    """

    @router.put("/v1/devices/self/proof-key")
    def put_proof_key(
        body: ProofKeyBody,
        device: Annotated[Device, Depends(require_local_device)],
    ) -> ProofKeyOut:
        """Store the Mac's proof key on the calling local device's row."""
        try:
            decode_proof_public_key(body.proof_public_key)
        except ValueError:
            raise HTTPException(status_code=422, detail="Not a P-256 public key.") from None
        if not tokens.set_proof_key(device.id, body.proof_public_key):
            raise HTTPException(404, detail="This device is no longer active.")
        _LOG.info("proof_key_enrolled", extra={"device_id": device.id})
        return ProofKeyOut(ok=True)
