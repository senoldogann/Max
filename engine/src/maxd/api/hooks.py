"""Signed hook calls and their secret provisioning.

``POST /hooks/{schedule_id}`` is the one route whose caller holds no
device token: a CI job, a Shortcut or a monitor proves itself with
the schedule's hook secret instead (see ``maxd.schedules.hooks`` for
the signing contract). It is exempt from the device token and the
``X-Max-API`` header for the same reason pairing exchange is: the
caller is not the app. Every authentication failure answers the same
401, whether the schedule is unknown, has no secret, or the signature
is bad or stale, so the route cannot be used to enumerate schedules;
the reason goes to one log line, never with the payload, the secret
or the signature.

Provisioning is ordinary device-authenticated API: rotating a secret
returns it once, deleting it turns the hook off. Rotating the secret
of a Full Auto schedule also needs a device proof, as creating or
editing one does (``maxd.store.hook_proof``). The secret itself
lives only in the Keychain (``maxd.schedules.hook_secrets``).
"""

import asyncio
import logging
import math
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from maxd.api.auth import require_device_token
from maxd.api.run_launch import EngineClosing, RunLauncher
from maxd.schedules.hook_secrets import HookSecretError, HookSecretStore, new_hook_secret
from maxd.schedules.hooks import (
    HOOK_RATE_LIMIT,
    HOOK_RATE_WINDOW_SECONDS,
    HOOK_REJECTED_LIMIT,
    MAX_HOOK_PAYLOAD_BYTES,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    HookRateLimiter,
    HookReplayGuard,
    check_hook_headers,
    hook_signature_matches,
)
from maxd.schedules.models import ProofBody, schedule_blocked
from maxd.schedules.scheduler import Clock
from maxd.settings import ProviderName as EngineProviderName
from maxd.store.device_proof import DeviceProof, DeviceProofError
from maxd.store.goals import ScheduleStore
from maxd.store.hook_proof import prove_hook_rotation

_LOG = logging.getLogger(__name__)

#: Signs nothing: an unknown schedule id is checked against it so the
#: refusal costs the same HMAC as a real id's bad signature.
_UNKNOWN_SECRET = new_hook_secret()


class HookRunOut(BaseModel):
    """A hook call was admitted; ``queued`` waits for a scheduled slot."""

    run_id: str | None
    conversation_id: str | None
    schedule_id: str
    state: Literal["started", "queued"]


class HookSecretIn(BaseModel):
    """The optional rotate body: the proof a Full Auto schedule needs."""

    model_config = ConfigDict(extra="forbid")

    proof: ProofBody | None = None


class HookSecretOut(BaseModel):
    """A freshly rotated hook secret, shown once and never stored here."""

    schedule_id: str
    hook_path: str
    secret: str = Field(repr=False)


def _refuse(status: int, code: str, error: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "error": error})


def _unauthorized(schedule_id: str, reason: str) -> HTTPException:
    # One line per rejected call, with the reason for the owner and
    # nothing the caller sent: no payload, secret or signature.
    _LOG.info("hook_rejected", extra={"schedule_id": schedule_id, "reason": reason})
    return _refuse(401, "hook_unauthorized", "Hook signature is missing, stale or invalid.")


async def _read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_HOOK_PAYLOAD_BYTES:
        raise _refuse(413, "hook_payload_too_large", "Hook payload is too large.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_HOOK_PAYLOAD_BYTES:
            raise _refuse(413, "hook_payload_too_large", "Hook payload is too large.")
        data.extend(chunk)
    return bytes(data)


async def delete_hook_secret_quietly(secrets: HookSecretStore, schedule_id: str) -> None:
    """Best-effort secret cleanup when its schedule is deleted.

    The schedule is already gone when this runs, so a Keychain
    failure must not fail the delete; the orphan item can start
    nothing, because the hook route looks the schedule up first.
    """
    try:
        await secrets.delete(schedule_id)
    except HookSecretError as error:
        _LOG.warning(
            "hook_secret_delete_failed",
            extra={"schedule_id": schedule_id, "reason": error.reason},
        )


class _HookRoute:
    """The admitted-call pipeline, with its two rate limiters."""

    def __init__(
        self,
        schedules: ScheduleStore,
        secrets: HookSecretStore,
        launcher: RunLauncher,
        clock: Clock,
        configured_provider: EngineProviderName,
    ) -> None:
        self._schedules = schedules
        self._secrets = secrets
        self._launcher = launcher
        self._clock = clock
        self._configured_provider = configured_provider
        self._accepted = HookRateLimiter(HOOK_RATE_LIMIT, HOOK_RATE_WINDOW_SECONDS)
        self._rejected = HookRateLimiter(HOOK_REJECTED_LIMIT, HOOK_RATE_WINDOW_SECONDS)
        self._replay = HookReplayGuard()

    async def call(self, schedule_id: str, request: Request) -> HookRunOut:
        body = await _read_body(request)
        # One clock reading for the whole call: the header window and
        # the replay check must judge the same instant, or a replay
        # whose window closes during the secret read finds its record
        # pruned (review-511-r1 finding 2).
        now = self._clock.now()
        checked = check_hook_headers(
            request.headers.get(TIMESTAMP_HEADER),
            request.headers.get(SIGNATURE_HEADER),
            now,
        )
        if isinstance(checked, str):
            raise _unauthorized(schedule_id, checked)
        # The budget is keyed by the path id and checked before the
        # lookup, so an unknown id turns to 429 exactly like a real
        # one (review-511-r1 finding 4).
        retry = self._rejected.retry_after(schedule_id, now)
        if retry is not None:
            raise self._rate_limited(schedule_id, retry)
        signature = request.headers.get(SIGNATURE_HEADER, "")
        schedule = self._schedules.get(schedule_id)
        if schedule is None:
            # Spend the same HMAC an unknown id would cost if it were
            # real; the result is thrown away.
            hook_signature_matches(_UNKNOWN_SECRET, checked, signature, body)
            self._rejected.record(schedule_id, now)
            raise _unauthorized(schedule_id, "unknown_schedule")
        secret = await self._secret(schedule_id)
        if secret is None or not hook_signature_matches(secret, checked, signature, body):
            self._rejected.record(schedule_id, now)
            reason = "no_secret" if secret is None else "bad_signature"
            raise _unauthorized(schedule_id, reason)
        payload = self._payload(schedule_id, body)
        if not schedule.enabled:
            raise _refuse(409, "hook_schedule_disabled", "This schedule is switched off.")
        if schedule_blocked(schedule, self._configured_provider) is not None:
            raise _refuse(
                409,
                "hook_schedule_blocked",
                "This schedule cannot run on the configured provider.",
            )
        return self._admit(schedule_id, payload, checked, signature, now)

    async def _secret(self, schedule_id: str) -> str | None:
        try:
            return await self._secrets.get(schedule_id)
        except HookSecretError as error:
            _LOG.warning(
                "hook_secret_unavailable",
                extra={"schedule_id": schedule_id, "reason": error.reason},
            )
            raise _refuse(
                503, "hook_secret_unavailable", "The hook secret cannot be read."
            ) from None

    def _payload(self, schedule_id: str, body: bytes) -> str:
        try:
            return body.decode("utf-8")
        except UnicodeDecodeError:
            _LOG.info(
                "hook_rejected",
                extra={"schedule_id": schedule_id, "reason": "payload_not_utf8"},
            )
            raise _refuse(
                422, "hook_payload_not_utf8", "Hook payload must be UTF-8 text."
            ) from None

    def _rate_limited(self, schedule_id: str, retry_after: float) -> HTTPException:
        _LOG.info("hook_rate_limited", extra={"schedule_id": schedule_id})
        refusal = _refuse(429, "hook_rate_limited", "Too many hook calls; retry later.")
        refusal.headers = {"Retry-After": str(max(1, math.ceil(retry_after)))}
        return refusal

    def _admit(
        self, schedule_id: str, payload: str, timestamp: int, signature: str, now: datetime
    ) -> HookRunOut:
        if self._replay.seen(schedule_id, signature, now):
            self._rejected.record(schedule_id, now)
            raise _unauthorized(schedule_id, "replay")
        try:
            self._launcher.refuse_when_closing()
        except EngineClosing:
            raise _refuse(503, "engine_stopping", "Max is stopping.") from None
        retry = self._accepted.retry_after(schedule_id, now)
        if retry is not None:
            raise self._rate_limited(schedule_id, retry)
        self._accepted.record(schedule_id, now)
        # Recorded before the launch, in the same synchronous step as
        # the check above, so two copies of one request racing on the
        # secret read cannot both be admitted. A call that is not
        # admitted after all forgets its record and may retry.
        self._replay.record(schedule_id, signature, timestamp)
        try:
            call = self._launcher.hook(schedule_id, payload)
        except EngineClosing:
            self._replay.forget(schedule_id, signature)
            raise _refuse(503, "engine_stopping", "Max is stopping.") from None
        except Exception:
            self._replay.forget(schedule_id, signature)
            raise
        if call.outcome == "dropped":
            self._replay.forget(schedule_id, signature)
            # The schedule changed between the check above and the
            # launch; the caller may retry against the new state.
            raise _refuse(409, "hook_schedule_changed", "This schedule just changed; retry.")
        state: Literal["started", "queued"] = "started" if call.outcome == "started" else "queued"
        _LOG.info(
            "hook_accepted",
            extra={"schedule_id": schedule_id, "run_id": call.run_id, "state": state},
        )
        return HookRunOut(
            run_id=call.run_id,
            conversation_id=call.conversation_id,
            schedule_id=schedule_id,
            state=state,
        )


_HOOK_RESPONSES: dict[int | str, dict[str, str]] = {
    401: {"description": "Missing, stale or invalid hook signature."},
    409: {"description": "The schedule is switched off or cannot run."},
    413: {"description": "Payload exceeds 64 KiB."},
    422: {"description": "Payload is not UTF-8 text."},
    429: {"description": "Hook rate limit exceeded; see Retry-After."},
    503: {"description": "The hook secret cannot be read, or Max is stopping."},
}


def register_hooks(
    public: APIRouter,
    protected: APIRouter,
    schedules: ScheduleStore,
    secrets: HookSecretStore,
    launcher: RunLauncher,
    clock: Clock,
    configured_provider: EngineProviderName,
) -> None:
    route = _HookRoute(schedules, secrets, launcher, clock, configured_provider)

    @public.post(
        "/hooks/{schedule_id}",
        status_code=202,
        responses=_HOOK_RESPONSES,
        openapi_extra={
            "parameters": [
                {
                    "name": "X-Max-Hook-Timestamp",
                    "in": "header",
                    "required": True,
                    "schema": {"type": "integer"},
                    "description": "Unix seconds when the caller signed.",
                },
                {
                    "name": "X-Max-Hook-Signature",
                    "in": "header",
                    "required": True,
                    "schema": {"type": "string"},
                    "description": ('sha256=<hex HMAC-SHA256(secret, "<timestamp>." + raw body)>'),
                },
            ],
            "requestBody": {
                "required": False,
                "content": {"text/plain": {"schema": {"type": "string"}}},
            },
        },
    )
    async def call_hook(schedule_id: str, request: Request) -> HookRunOut:
        return await route.call(schedule_id, request)

    _register_provisioning(protected, schedules, secrets)


async def _prove_rotation(
    schedules: ScheduleStore, schedule_id: str, proof: DeviceProof | None
) -> None:
    """404 for no schedule, 403 for a Full Auto one without a valid proof."""
    try:
        found = await asyncio.to_thread(
            prove_hook_rotation, schedules.database_path, schedule_id, proof
        )
    except DeviceProofError as error:
        # Every proof failure answers the same 403; the reason goes
        # only to the structured log, never to the client.
        _LOG.info("hook_secret_proof_rejected", extra={"reason": str(error)})
        raise _refuse(
            403,
            "needs_device_proof",
            "Arming the hook of a Full Auto schedule needs proof on this device.",
        ) from None
    if not found:
        raise HTTPException(404, detail="Schedule not found")


def _register_provisioning(
    protected: APIRouter, schedules: ScheduleStore, secrets: HookSecretStore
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
        await _prove_rotation(schedules, schedule_id, proof)
        secret = new_hook_secret()
        try:
            await secrets.put(schedule_id, secret)
        except HookSecretError as error:
            _LOG.warning(
                "hook_secret_unavailable",
                extra={"schedule_id": schedule_id, "reason": error.reason},
            )
            raise _refuse(
                503, "hook_secret_unavailable", "The hook secret cannot be stored."
            ) from None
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
            _LOG.warning(
                "hook_secret_unavailable",
                extra={"schedule_id": schedule_id, "reason": error.reason},
            )
            raise _refuse(
                503, "hook_secret_unavailable", "The hook secret cannot be removed."
            ) from None
        _LOG.info("hook_secret_deleted", extra={"schedule_id": schedule_id})
        return Response(status_code=204)
