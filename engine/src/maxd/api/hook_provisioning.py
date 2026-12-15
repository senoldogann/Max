"""Hook secret provisioning: rotate, delete, and disarm on loosening.

Ordinary device-authenticated API: rotating a secret returns it once,
deleting it turns the hook off. Rotating the secret of a Full Auto
schedule needs a device proof, as creating or editing one does
(``maxd.store.hook_proof``); a proof sent with an Ask Risky rotation is
verified and consumed too, never silently ignored (review-511-r2
finding 3).

A secret armed while the schedule was Ask Risky carries no proof, so
switching the schedule to Full Auto deletes it: the owner re-arms the
hook with a proof (review-511-r2 finding 3). One lock serializes
schedule patches with rotations, so a rotation cannot read Ask Risky,
lose the race to the loosening, and store its secret afterwards. The
secret itself lives only in the Keychain (``maxd.schedules.hook_secrets``).
"""

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from maxd.api.auth import require_device_token
from maxd.schedules.hook_secrets import HookSecretError, HookSecretStore, new_hook_secret
from maxd.schedules.models import ProofBody, SchedulePatch
from maxd.store.device_proof import DeviceProof, DeviceProofError
from maxd.store.goals import ScheduleStore
from maxd.store.hook_proof import prove_hook_rotation

_LOG = logging.getLogger(__name__)


class HookSecretIn(BaseModel):
    """The optional rotate body: the proof a Full Auto schedule needs."""

    model_config = ConfigDict(extra="forbid")

    proof: ProofBody | None = None


class HookSecretOut(BaseModel):
    """A freshly rotated hook secret, shown once and never stored here."""

    schedule_id: str
    hook_path: str
    secret: str = Field(repr=False)


def _unavailable(schedule_id: str, error: HookSecretError, words: str) -> HTTPException:
    _LOG.warning(
        "hook_secret_unavailable",
        extra={"schedule_id": schedule_id, "reason": error.reason},
    )
    return HTTPException(
        status_code=503,
        detail={"code": "hook_secret_unavailable", "error": f"The hook secret cannot be {words}."},
    )


async def disarm_before_loosening(
    schedules: ScheduleStore, secrets: HookSecretStore, schedule_id: str, patch: SchedulePatch
) -> None:
    """Delete the hook secret when ``patch`` would switch Ask Risky to Full Auto.

    The caller holds the provisioning lock. The secret goes first: a
    Keychain failure answers 503 and the schedule stays as it was, so
    there is never a Full Auto schedule with a secret armed without
    proof. A loosening refused later (no proof) leaves the hook off,
    which any bearer could do anyway with DELETE.
    """
    if patch.approval_mode != "full_auto":
        return
    prior = await asyncio.to_thread(schedules.get, schedule_id)
    if prior is None or prior.approval_mode == "full_auto":
        return
    try:
        # No armed hook (or no Keychain on this platform) needs no delete.
        if not await secrets.exists(schedule_id):
            return
        await secrets.delete(schedule_id)
    except HookSecretError as error:
        raise _unavailable(schedule_id, error, "removed") from None
    _LOG.info("hook_secret_disarmed", extra={"schedule_id": schedule_id})


async def _prove_rotation(
    schedules: ScheduleStore, schedule_id: str, proof: DeviceProof | None
) -> None:
    """404 for no schedule, 403 for a missing proof on Full Auto or any bad proof."""
    try:
        found = await asyncio.to_thread(
            prove_hook_rotation, schedules.database_path, schedule_id, proof
        )
    except DeviceProofError as error:
        # Every proof failure answers the same 403; the reason goes
        # only to the structured log, never to the client.
        _LOG.info("hook_secret_proof_rejected", extra={"reason": str(error)})
        raise HTTPException(
            status_code=403,
            detail={
                "code": "needs_device_proof",
                "error": "Arming the hook of a Full Auto schedule needs proof on this device.",
            },
        ) from None
    if not found:
        raise HTTPException(404, detail="Schedule not found")


def register_hook_provisioning(
    protected: APIRouter, schedules: ScheduleStore, secrets: HookSecretStore, lock: asyncio.Lock
) -> None:
    @protected.post(
        "/v1/schedules/{schedule_id}/hook-secret",
        status_code=201,
        responses={403: {"description": "A Full Auto schedule needs a device proof."}},
    )
    async def rotate_hook_secret(
        schedule_id: str,
        response: Response,
        device_id: Annotated[int, Depends(require_device_token)],
        body: HookSecretIn | None = None,
    ) -> HookSecretOut:
        proof = (
            DeviceProof(device_id, body.proof.challenge_id, body.proof.signature)
            if body is not None and body.proof is not None
            else None
        )
        secret = new_hook_secret()
        async with lock:
            await _prove_rotation(schedules, schedule_id, proof)
            try:
                await secrets.put(schedule_id, secret)
            except HookSecretError as error:
                raise _unavailable(schedule_id, error, "stored") from None
        response.headers["Cache-Control"] = "no-store"
        _LOG.info("hook_secret_rotated", extra={"schedule_id": schedule_id})
        return HookSecretOut(
            schedule_id=schedule_id, hook_path=f"/hooks/{schedule_id}", secret=secret
        )

    @protected.delete("/v1/schedules/{schedule_id}/hook-secret", status_code=204)
    async def delete_hook_secret(schedule_id: str) -> Response:
        if schedules.get(schedule_id) is None:
            raise HTTPException(404, detail="Schedule not found")
        try:
            await secrets.delete(schedule_id)
        except HookSecretError as error:
            raise _unavailable(schedule_id, error, "removed") from None
        _LOG.info("hook_secret_deleted", extra={"schedule_id": schedule_id})
        return Response(status_code=204)
