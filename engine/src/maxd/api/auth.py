"""Resolve a bearer at the device gate; local and paired identities stay distinct."""

from collections.abc import Mapping
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request

from maxd.pairing.sessions import DeviceSessions
from maxd.store.tokens import Device

WAITING = "waiting for approval on your Mac"

#: The device API version this engine speaks (docs/permissions.md,
#: release N+1). Protected device routes require it exactly.
API_VERSION = 3
API_VERSION_HEADER = "x-max-api"
API_VERSION_MISMATCH = "api_version_mismatch"
API_VERSION_ERROR = "This app is too old for your Mac. Update Max and try again."


def device_sessions(request: Request) -> DeviceSessions:
    return cast(DeviceSessions, request.app.state.device_sessions)


def require_device(request: Request) -> Device:
    """Reject unauthenticated, revoked, and pending devices.

    A plain ``def`` dependency, so FastAPI runs the SQLite lookup in
    its threadpool instead of on the event loop (task 183).
    """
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


def require_device_token(device: Annotated[Device, Depends(require_device)]) -> int:
    return device.id


def api_version_matches(headers: Mapping[str, str]) -> bool:
    """Whether a header mapping carries exactly ``X-Max-API: 3``."""
    return headers.get(API_VERSION_HEADER) == str(API_VERSION)


def require_api_version(request: Request) -> None:
    """Refuse protected device routes without ``X-Max-API: 3`` (426)."""
    if not api_version_matches(request.headers):
        raise HTTPException(
            status_code=426,
            detail={"code": API_VERSION_MISMATCH, "error": API_VERSION_ERROR},
        )


def require_local_device(device: Annotated[Device, Depends(require_device)]) -> Device:
    if device.kind != "local":
        raise HTTPException(status_code=403, detail="This action needs your Mac.")
    return device
