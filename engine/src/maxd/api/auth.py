"""Resolve a bearer at the device gate; local and paired identities stay distinct."""

from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request

from maxd.pairing.sessions import DeviceSessions
from maxd.store.tokens import Device

WAITING = "waiting for approval on your Mac"


def device_sessions(request: Request) -> DeviceSessions:
    return cast(DeviceSessions, request.app.state.device_sessions)


async def require_device(request: Request) -> Device:
    """Reject unauthenticated, revoked, and pending devices."""
    sessions = device_sessions(request)
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    device = sessions.store.lookup(token.strip()) if scheme.lower() == "bearer" else None
    now = sessions.now()
    if device is None or (
        device.pending_until is not None and device.pending_until <= now.timestamp()
    ):
        raise HTTPException(
            status_code=401,
            detail="missing or invalid device token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if device.pending_until is not None:
        raise HTTPException(status_code=403, detail=WAITING)
    sessions.authenticated(device, now)
    return device


async def require_device_token(device: Annotated[Device, Depends(require_device)]) -> int:
    return device.id


async def require_local_device(device: Annotated[Device, Depends(require_device)]) -> Device:
    if device.kind != "local":
        raise HTTPException(status_code=403, detail="This action needs your Mac.")
    return device
