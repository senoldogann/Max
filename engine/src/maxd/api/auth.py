"""Device-token authentication.

Every route except ``GET /v1/health`` requires
``Authorization: Bearer <device token>``. Loopback is not exempt, because
``tailscale serve`` delivers phone traffic on loopback too.
"""

from typing import cast

from fastapi import HTTPException, Request

from maxd.store import DeviceTokenStore


def require_device_token(request: Request) -> int:
    """Reject requests without a valid device token."""
    store = cast(DeviceTokenStore, request.app.state.token_store)
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    device_id = store.device_id(token.strip()) if scheme.lower() == "bearer" else None
    if device_id is None:
        raise HTTPException(
            status_code=401,
            detail="missing or invalid device token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return device_id
