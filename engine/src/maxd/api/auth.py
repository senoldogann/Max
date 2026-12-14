"""Resolve a bearer at the device gate; local and paired identities stay distinct."""

from collections.abc import Mapping
from typing import Annotated, assert_never, cast

from fastapi import Depends, HTTPException, Request

from maxd.pairing.sessions import DeviceSessions
from maxd.store.device_status import device_status
from maxd.store.tokens import Device

WAITING = "waiting for approval on your Mac"

#: The device API version this engine speaks. Protected device routes
#: require it exactly. A new route an app reaches only when
#: ``GET /v1/version`` lists its feature does not bump it.
API_VERSION = 3
API_VERSION_HEADER = "x-max-api"
API_VERSION_MISMATCH = "api_version_mismatch"
API_VERSION_ERROR = "This app is too old for your Mac. Update Max and try again."
API_VERSION_ERROR_MAC = (
    "Max on your Mac is older than this app. Update Max on the Mac and try again."
)


def device_sessions(request: Request) -> DeviceSessions:
    return cast(DeviceSessions, request.app.state.device_sessions)


def require_device(request: Request) -> Device:
    """Reject unauthenticated, revoked, expired and waiting devices.

    The status comes from ``store/device_status.py``; only an active
    device is returned. A plain ``def`` dependency, so FastAPI runs the SQLite lookup in
    its threadpool instead of on the event loop (task 183).
    """
    sessions = device_sessions(request)
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    device = sessions.store.lookup(token.strip()) if scheme.lower() == "bearer" else None
    now = sessions.now()
    if device is None:
        raise _invalid_token()
    status = device_status(device.pending_until, device.revoked_at, now.timestamp())
    match status:
        case "active":
            sessions.authenticated(device, now)
            return device
        case "waiting":
            raise HTTPException(status_code=403, detail=WAITING)
        case "expired" | "revoked":
            raise _invalid_token()
        case _:
            assert_never(status)


def _invalid_token() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="missing or invalid device token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_device_token(device: Annotated[Device, Depends(require_device)]) -> int:
    return device.id


def api_version_matches(headers: Mapping[str, str]) -> bool:
    """Whether a header mapping carries this engine's API version."""
    return headers.get(API_VERSION_HEADER) == str(API_VERSION)


def api_version_error(headers: Mapping[str, str]) -> str:
    """The 426 sentence naming the side to update (task 365).

    A header higher than this engine means the app is newer and the
    Mac's Max is the old side; a lower, missing or unparseable value
    keeps the app-too-old sentence. The apps show their own localized
    text; this sentence is for logs and other clients.
    """
    try:
        sent = int(headers.get(API_VERSION_HEADER) or "")
    except ValueError:
        return API_VERSION_ERROR
    return API_VERSION_ERROR_MAC if sent > API_VERSION else API_VERSION_ERROR


def require_api_version(request: Request) -> None:
    """Refuse protected device routes on another API version (426)."""
    if not api_version_matches(request.headers):
        raise HTTPException(
            status_code=426,
            detail={
                "code": API_VERSION_MISMATCH,
                "error": api_version_error(request.headers),
                "api_version": API_VERSION,
            },
        )


def require_local_device(device: Annotated[Device, Depends(require_device)]) -> Device:
    if device.kind != "local":
        raise HTTPException(status_code=403, detail="This action needs your Mac.")
    return device
