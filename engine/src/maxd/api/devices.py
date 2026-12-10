"""Device-authenticated APNs push token registration."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StringConstraints

from maxd.api.auth import require_device_token
from maxd.settings import PushEnvironment
from maxd.store import DeviceTokenStore

#: APNs device tokens vary in length; Apple asks for even-length hex, 32 to 100 bytes.
_HEX_TOKEN = StringConstraints(pattern=r"^(?:[0-9a-fA-F]{2}){32,100}$")


class PushTokenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: Annotated[str, _HEX_TOKEN]
    environment: PushEnvironment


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
