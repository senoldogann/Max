"""Owner-data routes: the plain counts, one export archive, and the erase.

Both listeners mount these on the protected router, so any active device may
read the counts and the archive. Erasing is guarded twice: the owner types the
confirmation word, and a paired device adds a signed device proof
(``docs/privacy.md``). The Mac's local device needs only the typed word,
because the local token file on the Mac's disk is already the owner trust
root and a Mac without Touch ID must still be able to erase.
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict

from maxd import __version__
from maxd.api.auth import require_device
from maxd.api.hooks import delete_hook_secret_quietly
from maxd.api.parts import EngineParts
from maxd.browser.profile.errors import CookieImportError
from maxd.browser.profile.holder import profile_holder_pid
from maxd.privacy.archive import archive_file_name, build_export_archive
from maxd.privacy.collect import collect_export
from maxd.privacy.erase import (
    EraseResult,
    EraseStoreMissing,
    confirms_erase,
    consume_erase_proof,
    erase_max,
    require_store,
)
from maxd.privacy.summary import read_privacy_summary
from maxd.schedules.models import ProofBody
from maxd.settings import Settings
from maxd.store.device_proof import DeviceProof, DeviceProofError
from maxd.store.tokens import Device

logger = logging.getLogger(__name__)
#: The browser profile's name in ``failed_paths`` (``erase_files.ERASE_PATHS``).
CHROME_PROFILE = "chrome-profile"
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


def _refused(message: str) -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={"code": "needs_device_proof", "error": message},
        headers=_PRIVATE,
    )


_NEEDS_PROOF = "Erasing from this device needs biometric proof."
_NO_STORE = HTTPException(
    status_code=409, detail="Max has no store to erase in this data directory.", headers=_PRIVATE
)


def _check_owner(settings: Settings, device: Device, body: EraseBody) -> None:
    """The store is there, and a paired device's proof is valid and now spent.

    Runs before any run is stopped, so a refused erase changes nothing.
    """
    if device.kind != "paired":
        require_store(settings)
        return
    if body.proof is None:
        raise _refused(_NEEDS_PROOF)
    proof = DeviceProof(device.id, body.proof.challenge_id, body.proof.signature)
    consume_erase_proof(settings, proof)


async def _kill_shell_jobs(parts: EngineParts) -> None:
    """Kill every background shell job before the erase starts, so none is left
    running while its workspace goes (recheck-386-r3)."""
    if parts.kill_shell_jobs is None:
        return
    try:
        await parts.kill_shell_jobs()
    except Exception:
        logger.exception("erase_shell_jobs_failed")


async def _quiet(settings: Settings, parts: EngineParts) -> tuple[str, ...]:
    """Stop every run, kill every background shell job, end a teach lesson and
    close Chrome before the rows and the profile go, so nothing in flight writes
    them back (review-386).

    Names the profile when Chrome did not close in time, or when another
    Chrome, such as the owner's sign-in window, still holds it: either may
    write the profile back after the erase removes it (recheck-386-r2, F2;
    PR #418 review).
    """
    await parts.launcher.stop_all()
    await _kill_shell_jobs(parts)
    await parts.teach.end_lesson()
    if parts.reset_browser is not None and not await parts.reset_browser():
        return (CHROME_PROFILE,)
    if await asyncio.to_thread(_profile_held, settings):
        return (CHROME_PROFILE,)
    return ()


def _profile_held(settings: Settings) -> bool:
    """Whether a Chrome outside the browser service holds Max's profile; an
    unreadable lock cannot prove it is free."""
    try:
        return profile_holder_pid(settings.chrome_profile_dir) is not None
    except CookieImportError:
        return True


def _revoke_now(parts: EngineParts) -> Callable[[tuple[int, ...]], None]:
    """Close the revoked devices' live sockets on the loop as soon as the
    erase commits, not after its scrub and files (recheck-386-r2, F1)."""
    loop = asyncio.get_running_loop()

    def revoke(device_ids: tuple[int, ...]) -> None:
        for device_id in device_ids:
            loop.call_soon_threadsafe(parts.sessions.revoke, device_id)

    return revoke


async def _run_erase(settings: Settings, parts: EngineParts) -> EraseResult:
    """Stop, erase and settle; runs under the gate ``_erase`` holds."""
    try:
        unclosed = await _quiet(settings, parts)
    finally:
        await parts.launcher.erase_gate.drain_draft_sends()
    # Off the event loop: the erase does SQLite, VACUUM and file work.
    result = await asyncio.to_thread(
        erase_max, settings, (parts.ideas.store.locked(),), _revoke_now(parts)
    )
    if unclosed:
        logger.warning("erase_chrome_still_open")
        failed = (*result.failed_paths, *(n for n in unclosed if n not in result.failed_paths))
        result = replace(result, failed_paths=failed)
    await _settle(parts, result)
    return result


async def _erase(settings: Settings, parts: EngineParts) -> EraseResult:
    """Stop, erase and settle with the erase gate up, so no run, scheduled
    fire, retry, browser action or lesson starts until the erase is settled
    (recheck-386-r2, fix 1).

    The gate stays up until the erase finishes or fails, even when shutdown
    cancels the request: the work runs in its own task, and a cancelled
    caller waits for that task before the gate lowers (recheck-386-r3)."""
    with parts.launcher.erase_gate.held():
        erasing = asyncio.create_task(_run_erase(settings, parts))
        try:
            return await asyncio.shield(erasing)
        except asyncio.CancelledError:
            while not erasing.done():
                try:
                    await asyncio.shield(erasing)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    logger.exception("erase_failed_during_shutdown")
                    break
            if erasing.done() and not erasing.cancelled():
                _ = erasing.exception()
            raise


async def _settle(parts: EngineParts, result: EraseResult) -> None:
    """What the erase owes outside the store; never raises, the rows are gone."""
    for device_id in result.revoked_devices:
        # Closes the revoked devices' live sockets and streams.
        parts.sessions.revoke(device_id)
    parts.pairing.notify()
    # The scheduler holds the schedule list it read; wake it so it re-reads
    # the empty store instead of firing a deleted schedule at its next tick.
    parts.schedules_changed.set()
    for schedule_id in result.schedule_ids:
        await delete_hook_secret_quietly(parts.hook_secrets, schedule_id)
    if parts.chat_deleted is None:
        return
    for conversation_id in result.conversation_ids:
        try:
            # The erased chats' background shell jobs die with them.
            await parts.chat_deleted(conversation_id)
        except Exception:
            logger.exception("erase_chat_jobs_failed")


def _out(result: EraseResult) -> EraseOut:
    return EraseOut(
        erased=True,
        removed_rows=result.removed_rows,
        removed_paths=result.removed_paths,
        unpaired_devices=result.unpaired_devices,
        failed_paths=list(result.failed_paths),
    )


def _register_summary(router: APIRouter, settings: Settings, parts: EngineParts) -> None:
    # Plain def: the counts read the store, so they run on the thread pool.
    @router.get("/v1/privacy")
    def privacy_summary(response: Response) -> PrivacySummaryOut:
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


def _register_export(router: APIRouter, settings: Settings, parts: EngineParts) -> None:
    # Plain def: reading the store and zipping it never blocks the event loop.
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
    def export_data() -> Response:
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


def _register_erase(router: APIRouter, settings: Settings, parts: EngineParts) -> None:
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
        try:
            await asyncio.to_thread(_check_owner, settings, device, body)
        except DeviceProofError as error:
            logger.info("erase_proof_rejected", extra={"reason": str(error)})
            raise _refused(_NEEDS_PROOF) from None
        except EraseStoreMissing:
            raise _NO_STORE from None
        try:
            result = await _erase(settings, parts)
        except EraseStoreMissing:
            raise _NO_STORE from None
        return _out(result)


def register_privacy(router: APIRouter, settings: Settings, parts: EngineParts) -> None:
    """Mount the summary, the export and the erase on the protected router."""
    _register_summary(router, settings, parts)
    _register_export(router, settings, parts)
    _register_erase(router, settings, parts)
