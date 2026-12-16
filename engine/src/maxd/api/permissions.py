"""macOS grant report, and the local route that asks for Calendar access."""

import asyncio
from dataclasses import replace
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict

from maxd.api.auth import require_api_version, require_local_device
from maxd.calendar.adapter import CalendarUnavailable, request_access
from maxd.desktop.escape_stop import EscapeStop
from maxd.desktop.permissions import Permissions, PermissionsUnsupported, read_permissions
from maxd.store.tokens import Device

_LOCAL = Annotated[Device, Depends(require_local_device)]


class PermissionRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["calendar", "reminders"]


def register_permissions(router: APIRouter, esc_stop: EscapeStop) -> None:
    @router.get("/v1/permissions")
    def permissions(response: Response) -> Permissions:
        response.headers["Cache-Control"] = "no-store"
        return _report(esc_stop)


def register_permission_request(router: APIRouter, esc_stop: EscapeStop) -> None:
    """Mount the ask route on the Mac listener only (task 440).

    The prompt belongs to MaxAgent, so only the Mac app may trigger it;
    a paired phone over the tailnet must not raise a dialog on the Mac.
    One ask at a time: a second click waits for the first prompt.
    """
    lock = asyncio.Lock()

    @router.post(
        "/v1/permissions/request",
        dependencies=[Depends(require_api_version)],
    )
    async def request_permission(
        body: PermissionRequestBody, _local: _LOCAL, response: Response
    ) -> Permissions:
        response.headers["Cache-Control"] = "no-store"
        async with lock:
            try:
                await asyncio.to_thread(request_access, body.kind)
            except CalendarUnavailable as error:
                raise HTTPException(501, str(error)) from error
            except (ImportError, AttributeError) as error:
                raise HTTPException(503, "Mac permission checks are not installed.") from error
            return await asyncio.to_thread(_report, esc_stop)


def _report(esc_stop: EscapeStop) -> Permissions:
    try:
        return replace(read_permissions(), esc_stop=esc_stop.readiness())
    except PermissionsUnsupported as error:
        raise HTTPException(501, str(error)) from error
    except (ImportError, AttributeError) as error:
        raise HTTPException(503, "Mac permission checks are not installed.") from error
