"""Device-authenticated, read-only macOS grant report."""

from dataclasses import replace

from fastapi import APIRouter, HTTPException, Response

from maxd.desktop.escape_stop import EscapeStop
from maxd.desktop.permissions import Permissions, PermissionsUnsupported, read_permissions


def register_permissions(router: APIRouter, esc_stop: EscapeStop) -> None:
    @router.get("/v1/permissions")
    def permissions(response: Response) -> Permissions:
        response.headers["Cache-Control"] = "no-store"
        try:
            return replace(read_permissions(), esc_stop=esc_stop.readiness())
        except PermissionsUnsupported as error:
            raise HTTPException(501, str(error)) from error
        except (ImportError, AttributeError) as error:
            raise HTTPException(503, "Mac permission checks are not installed.") from error
