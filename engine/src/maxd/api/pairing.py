"""Pairing and device routes; privileged pairing actions are mounted only on the Mac."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import EventSourceResponse
from fastapi.sse import ServerSentEvent
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr, ValidationError

from maxd.api.auth import require_device, require_local_device
from maxd.pairing.input import caller_identity, device_name, renamed_device_name
from maxd.pairing.sessions import DeviceSessions
from maxd.pairing.state import InvalidCode, Pairing, TooManyAttempts
from maxd.store.device_proof import decode_proof_public_key, encode_base64url
from maxd.store.tokens import Device, DeviceKind

_LOCAL = Annotated[Device, Depends(require_local_device)]
_ACTIVE = Annotated[Device, Depends(require_device)]
_MAX_EXCHANGE_BYTES = 4096


class PairingCodeOut(BaseModel):
    code: str = Field(repr=False)
    expires_at: AwareDatetime
    url: str | None


class ExchangeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: SecretStr
    device_name: str
    # Optional so old apps still pair; when present it must be a P-256
    # SPKI in base64url without padding (docs/device-proof.md).
    proof_public_key: str | None = None


class ExchangeOut(BaseModel):
    device_id: int
    token: str = Field(repr=False)
    status: Literal["pending"]


class PendingDeviceOut(BaseModel):
    id: int
    name: str
    tailscale_login: str | None
    created_at: str
    expires_at: AwareDatetime
    proof_key: bool


class PairingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    allow: bool


class RenameDeviceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str


class DeviceOut(BaseModel):
    id: int
    name: str
    kind: DeviceKind
    created_at: str
    last_seen_at: AwareDatetime | None
    current: bool
    proof_key: bool


def _pending_out(device: Device) -> PendingDeviceOut:
    """One pending device with the moment maxd revokes it unless the owner decides."""
    if device.pending_until is None:
        raise ValueError(f"device {device.id} is listed as pending without a deadline")
    return PendingDeviceOut(
        id=device.id,
        name=device.name,
        tailscale_login=device.tailscale_login,
        created_at=device.created_at,
        expires_at=datetime.fromtimestamp(device.pending_until, UTC),
        proof_key=device.proof_key,
    )


def _pending(pairing: Pairing) -> list[PendingDeviceOut]:
    return [_pending_out(d) for d in pairing.pending()]


def register_local_pairing(router: APIRouter, pairing: Pairing, url: str | None) -> None:
    @router.post("/v1/pairing")
    async def create_code(_local: _LOCAL, response: Response) -> PairingCodeOut:
        code, expires = await pairing.issue()
        response.headers["Cache-Control"] = "no-store"
        return PairingCodeOut(code=code, expires_at=expires, url=url)

    @router.get("/v1/pairing/pending")
    async def list_pending(_local: _LOCAL) -> list[PendingDeviceOut]:
        return _pending(pairing)

    @router.post("/v1/pairing/pending/{device_id}/decision", status_code=204)
    async def decide(device_id: int, body: PairingDecision, _local: _LOCAL) -> Response:
        if not pairing.decide(device_id, body.allow):
            raise HTTPException(status_code=404, detail="Pending device not found.")
        return Response(status_code=204)

    @router.get("/v1/pairing/events", response_class=EventSourceResponse)
    async def pending_events(_local: _LOCAL) -> AsyncIterator[ServerSentEvent]:
        while True:
            changed = pairing.changed
            yield ServerSentEvent(event="pairing_pending", data=_pending(pairing))
            await changed.wait()


async def _exchange_body(request: Request) -> ExchangeBody:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > _MAX_EXCHANGE_BYTES:
            raise HTTPException(status_code=413, detail="Pairing request is too large.")
        data.extend(chunk)
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if (
        not media_type
        or media_type == "application/json"
        or (media_type.startswith("application/") and media_type.endswith("+json"))
    ):
        try:
            return ExchangeBody.model_validate_json(data)
        except ValidationError:
            pass
    # Never echo credential inputs in a validation error.
    raise HTTPException(status_code=422, detail="A pairing code and device name are required.")


def register_exchange(router: APIRouter, pairing: Pairing, tailnet: bool) -> None:
    @router.post(
        "/v1/pairing/exchange",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": ExchangeBody.model_json_schema()}},
            }
        },
        responses={
            413: {"description": "Body exceeds 4096 bytes."},
            422: {"description": "Invalid pairing input."},
            429: {"description": "Caller limit exceeded."},
        },
    )
    async def exchange(request: Request, response: Response) -> ExchangeOut:
        peer = request.client.host if request.client is not None else "unknown"
        caller, login = caller_identity(
            tailnet,
            peer,
            request.headers.get("tailscale-user-login", ""),
            request.headers.get("x-forwarded-for", ""),
        )
        try:
            pairing.count_attempt(caller)
        except TooManyAttempts:
            raise HTTPException(status_code=429, detail="Try pairing again in a minute.") from None
        body = await _exchange_body(request)
        try:
            name = device_name(body.device_name)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        proof_key = None
        if body.proof_public_key is not None:
            try:
                proof_key = encode_base64url(decode_proof_public_key(body.proof_public_key))
            except ValueError:
                raise HTTPException(
                    status_code=422,
                    detail="The proof public key is not a P-256 key.",
                ) from None
        try:
            key, token = await pairing.exchange(
                body.code.get_secret_value(), name, login, proof_key
            )
        except InvalidCode:
            raise HTTPException(
                status_code=400, detail="Pairing code is invalid or expired."
            ) from None
        response.headers["Cache-Control"] = "no-store"
        return ExchangeOut(device_id=key, token=token, status="pending")


def register_devices(router: APIRouter, sessions: DeviceSessions, pairing: Pairing) -> None:
    @router.get("/v1/devices")
    async def devices(current: _ACTIVE) -> list[DeviceOut]:
        return [
            DeviceOut(
                id=d.id,
                name=d.name,
                kind=d.kind,
                created_at=d.created_at,
                last_seen_at=sessions.last_seen(d.id),
                current=d.id == current.id,
                proof_key=d.proof_key,
            )
            for d in sessions.store.list_active()
        ]

    @router.patch("/v1/devices/{device_id}", status_code=204)
    async def rename(device_id: int, body: RenameDeviceBody, _current: _ACTIVE) -> Response:
        # The local token and any paired device may rename any device: the
        # owner owns both ends, and the phone is where a wrong name is seen.
        try:
            name = renamed_device_name(body.name)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        if not sessions.store.rename(device_id, name):
            raise HTTPException(status_code=404, detail="Device not found.")
        return Response(status_code=204)

    @router.delete("/v1/devices/{device_id}", status_code=204)
    async def revoke(device_id: int, current: _ACTIVE) -> Response:
        outcome = sessions.store.revoke(current, device_id, sessions.now())
        if outcome == "forbidden":
            raise HTTPException(status_code=403, detail="You can only remove this device.")
        if outcome == "local":
            raise HTTPException(status_code=409, detail="Your Mac cannot be removed here.")
        if outcome == "not_found":
            raise HTTPException(status_code=404, detail="Device not found.")
        sessions.revoke(device_id)
        pairing.notify()
        return Response(status_code=204)
