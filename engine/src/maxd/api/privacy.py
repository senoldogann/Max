"""Owner-data routes: the plain counts, one export archive, and the erase.

Both listeners mount these on the protected router, so any active device may
read the counts and the archive. Erasing is guarded twice: the owner types the
confirmation word, and a paired device adds a signed device proof
(``docs/privacy.md``). The Mac's local device needs only the typed word,
because the local token file on the Mac's disk is already the owner trust
root and a Mac without Touch ID must still be able to erase.
"""

import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict

from maxd import __version__
from maxd.api.auth import require_device
from maxd.api.parts import EngineParts
from maxd.privacy.archive import archive_file_name, build_export_archive
from maxd.privacy.collect import collect_export
from maxd.privacy.erase import (
    EraseProofRequired,
    EraseStoreMissing,
    confirms_erase,
    erase_max,
)
from maxd.privacy.summary import read_privacy_summary
from maxd.schedules.models import ProofBody
from maxd.settings import Settings
from maxd.store.device_proof import DeviceProof, DeviceProofError
from maxd.store.tokens import Device

logger = logging.getLogger(__name__)
_PRIVATE = {"Cache-Control": "no-store"}


class PrivacySummaryOut(BaseModel):
    """What Max keeps on this Mac, as counts and a size."""

    conversations: int
    messages: int
    goals: int
    schedules: int
    paired_devices: int
    memory_bytes: int


class EraseBody(BaseModel):
    """The typed confirmation, plus the proof a paired device must sign."""

    model_config = ConfigDict(extra="forbid")

    confirm: str
    proof: ProofBody | None = None


class EraseOut(BaseModel):
    """What the erase removed; ``failed_paths`` are named to the owner."""

    erased: bool
    removed_rows: int
    removed_paths: int
    unpaired_devices: int
    failed_paths: list[str]


def _proof(device: Device, body: EraseBody) -> DeviceProof | None:
    if body.proof is None:
        return None
    return DeviceProof(device.id, body.proof.challenge_id, body.proof.signature)


def _refused(message: str) -> dict[str, str]:
    return {"code": "needs_device_proof", "error": message}


def register_privacy(router: APIRouter, settings: Settings, parts: EngineParts) -> None:
    """Mount the summary, the export and the erase on the protected router."""

    @router.get("/v1/privacy")
    async def privacy_summary(response: Response) -> PrivacySummaryOut:
        response.headers.update(_PRIVATE)
        counts = read_privacy_summary(settings, parts.files)
        return PrivacySummaryOut(
            conversations=counts.conversations,
            messages=counts.messages,
            goals=counts.goals,
            schedules=counts.schedules,
            paired_devices=counts.paired_devices,
            memory_bytes=counts.memory_bytes,
        )

    @router.get(
        "/v1/privacy/export",
        response_class=Response,
        responses={
            200: {
                "description": "One zip archive of the owner's data.",
                "content": {"application/zip": {}},
            }
        },
    )
    async def export_data() -> Response:
        exported_at = datetime.now(UTC)
        data = collect_export(
            settings,
            parts.files,
            parts.conversation_store,
            parts.goals.list(),
            parts.schedules.list(None),
            exported_at,
            __version__,
        )
        archive = build_export_archive(data)
        name = archive_file_name(exported_at)
        logger.info("owner_exported", extra={"bytes": len(archive)})
        return Response(
            content=archive,
            media_type="application/zip",
            headers={**_PRIVATE, "Content-Disposition": f'attachment; filename="{name}"'},
        )

    @router.post("/v1/privacy/erase")
    async def erase_data(
        body: EraseBody, device: Annotated[Device, Depends(require_device)]
    ) -> EraseOut:
        if not confirms_erase(body.confirm):
            raise HTTPException(
                status_code=422,
                detail="Type the word erase to confirm, then try again.",
                headers=_PRIVATE,
            )
        if device.kind == "paired" and body.proof is None:
            raise HTTPException(
                status_code=403,
                detail=_refused("Erasing from this device needs biometric proof."),
                headers=_PRIVATE,
            )
        paired = [item.id for item in parts.token_store.list_active() if item.kind == "paired"]
        # Stop every run before the rows that describe it go.
        await parts.launcher.stop_all()
        try:
            result = erase_max(settings, device, _proof(device, body))
        except (EraseProofRequired, DeviceProofError) as error:
            logger.info("erase_proof_rejected", extra={"reason": str(error)})
            raise HTTPException(
                status_code=403,
                detail=_refused("Erasing from this device needs biometric proof."),
                headers=_PRIVATE,
            ) from None
        except EraseStoreMissing:
            raise HTTPException(
                status_code=409,
                detail="Max has no store to erase in this data directory.",
                headers=_PRIVATE,
            ) from None
        for device_id in paired:
            parts.sessions.revoke(device_id)
        parts.pairing.notify()
        # The scheduler holds the schedule list it read; wake it so it re-reads
        # the empty store instead of firing a deleted schedule at its next tick.
        parts.schedules_changed.set()
        return EraseOut(
            erased=True,
            removed_rows=result.removed_rows,
            removed_paths=result.removed_paths,
            unpaired_devices=result.unpaired_devices,
            failed_paths=list(result.failed_paths),
        )
