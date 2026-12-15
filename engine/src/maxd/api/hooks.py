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

Provisioning (rotate, delete, and disarming on a switch to Full
Auto) is ``maxd.api.hook_provisioning``.
"""

import asyncio
import logging
import math
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from maxd.api.hook_provisioning import register_hook_provisioning
from maxd.api.not_started import ERASE_IN_PROGRESS, ERASING_MESSAGE
from maxd.api.run_launch import EngineClosing, RunLauncher
from maxd.engine_closing import EngineErasing
from maxd.schedules.hook_secrets import HookSecretError, HookSecretStore, new_hook_secret
from maxd.schedules.hooks import (
    HOOK_LIMITER_MAX_IDS,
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
from maxd.schedules.models import ScheduleOut, schedule_blocked
from maxd.schedules.scheduler import Clock
from maxd.settings import ProviderName as EngineProviderName
from maxd.store.goals import ScheduleStore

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


def _refuse(status: int, code: str, error: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "error": error})


def _stopping(error: EngineClosing) -> HTTPException:
    if isinstance(error, EngineErasing):
        return _refuse(503, ERASE_IN_PROGRESS, ERASING_MESSAGE)
    return _refuse(503, "engine_stopping", "Max is stopping.")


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
        self._accepted = HookRateLimiter(
            HOOK_RATE_LIMIT, HOOK_RATE_WINDOW_SECONDS, max_ids=HOOK_LIMITER_MAX_IDS
        )
        self._rejected = HookRateLimiter(
            HOOK_REJECTED_LIMIT, HOOK_RATE_WINDOW_SECONDS, max_ids=HOOK_LIMITER_MAX_IDS
        )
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
        schedule = self._spend_place(schedule_id, now)
        signature = request.headers.get(SIGNATURE_HEADER, "")
        if schedule is None:
            # Spend the same HMAC an unknown id would cost if it were
            # real; the result is thrown away.
            hook_signature_matches(_UNKNOWN_SECRET, checked, signature, body)
            raise _unauthorized(schedule_id, "unknown_schedule")
        secret = await self._secret(schedule_id)
        if secret is None or not hook_signature_matches(secret, checked, signature, body):
            reason = "no_secret" if secret is None else "bad_signature"
            raise _unauthorized(schedule_id, reason)
        # From here to the replay record in ``_admit`` nothing awaits,
        # so two copies of one request racing on the secret read cannot
        # both be admitted.
        if self._replay.seen(schedule_id, signature, now):
            raise _unauthorized(schedule_id, "replay")
        self._rejected.give_back(schedule_id, now)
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

    def _spend_place(self, schedule_id: str, now: datetime) -> ScheduleOut | None:
        """Spend one rejected-call place for ``schedule_id`` and return its schedule.

        The budget is keyed by the path id and spent before the secret
        read, so an unknown id turns to 429 exactly like a real one
        (review-511-r1 finding 4). The place is given back only once the
        call proves itself, so concurrent bad calls cannot all pass a
        check before any of them counts, and a failed Keychain read counts
        too (review-511-r2 finding 1). A real schedule is still admitted
        when a flood of invented ids filled the limiter (review-525-r2
        finding 4), so only that refusal looks the schedule up before
        answering; any other 429 touches no database (review-624 finding 4).
        Nothing here awaits, so the take stays atomic with its check.
        """
        retry = self._rejected.take(schedule_id, now)
        if retry is None:
            return self._schedules.get(schedule_id)
        schedule = (
            self._schedules.get(schedule_id) if self._rejected.full_for(schedule_id) else None
        )
        if schedule is not None:
            retry = self._rejected.take(schedule_id, now, known=True)
        if retry is not None:
            raise self._rate_limited(schedule_id, retry)
        return schedule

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
        try:
            self._launcher.refuse_when_closing()
        except EngineClosing as error:
            raise _stopping(error) from None
        retry = self._accepted.take(schedule_id, now)
        if retry is not None:
            raise self._rate_limited(schedule_id, retry)
        # Recorded before the launch, in the same synchronous step as
        # the replay check in ``call``, so two copies of one request racing on the
        # secret read cannot both be admitted. A call that is not
        # admitted after all forgets its record and may retry.
        self._replay.record(schedule_id, signature, timestamp)
        try:
            call = self._launcher.hook(schedule_id, payload)
        except EngineClosing as error:
            self._replay.forget(schedule_id, signature)
            raise _stopping(error) from None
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
    lock: asyncio.Lock,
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

    register_hook_provisioning(protected, schedules, secrets, lock)
