"""Device-authenticated CRUD for goals and schedules."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError

from maxd.agent.local_time import LocalTimeUnavailable
from maxd.api.auth import require_api_version, require_device_token, require_local_device
from maxd.api.hook_provisioning import disarm_before_loosening
from maxd.api.not_started import ERASE_IN_PROGRESS, ERASING_MESSAGE
from maxd.api.responses import ChatRunState
from maxd.api.scheduled_queue import RunNowCall
from maxd.engine_closing import EngineClosing, EngineErasing
from maxd.schedules.hold import SchedulerHoldIn, SchedulerHoldOut
from maxd.schedules.hook_secrets import HookSecretError, HookSecretStore
from maxd.schedules.models import (
    GoalOut,
    GoalPatch,
    GoalSpec,
    ScheduleClaudeChoice,
    ScheduleCreate,
    ScheduleOut,
    SchedulePatch,
    ScheduleSpec,
    schedule_blocked,
)
from maxd.schedules.scheduler import Clock
from maxd.settings import ProviderName as EngineProviderName
from maxd.store.device_proof import DeviceProof, DeviceProofError
from maxd.store.goal_tree import GoalHasChildrenError, InvalidGoalParentError
from maxd.store.goals import (
    GoalInUseError,
    GoalStore,
    ScheduleIntentTakenError,
    ScheduleStore,
    TooManyEnabledSchedulesError,
    UnknownGoalError,
    UnsupportedScheduleModelError,
)
from maxd.store.runs import RunStore
from maxd.store.tokens import Device

_LOG = logging.getLogger(__name__)


def _get[T](record: T | None, what: str) -> T:
    if record is None:
        raise HTTPException(404, detail=f"{what} not found")
    return record


def _refuse(status: int, code: str, error: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "error": error})


class ScheduleRunNowOut(BaseModel):
    """The answer to Run now: the started run, or one waiting its turn."""

    run_id: str | None
    conversation_id: str | None
    schedule_id: str
    state: Literal["started", "queued"]


class ScheduleRunOut(BaseModel):
    """One run of a schedule, newest first in its history."""

    id: str
    status: ChatRunState
    created_at: str
    finished_at: str | None


def _write[T](operation: Callable[[], T]) -> T:
    try:
        return operation()
    except InvalidGoalParentError as error:
        raise RequestValidationError(
            [{"type": "value_error", "loc": ("body", "parent_id"), "msg": str(error)}]
        ) from None
    except UnknownGoalError:
        raise RequestValidationError(
            [{"type": "value_error", "loc": ("body", "goal_id"), "msg": "Goal not found."}]
        ) from None
    except TooManyEnabledSchedulesError:
        # The type is the wire code the apps localize, like the
        # cron floor's `cron_too_frequent`.
        raise RequestValidationError(
            [
                {
                    "type": "too_many_enabled_schedules",
                    "loc": ("body", "enabled"),
                    "msg": "You can have at most 20 schedules on at once.",
                }
            ]
        ) from None
    except ValidationError as error:
        raise RequestValidationError(
            [
                {**item, "loc": ("body", *item["loc"])}
                for item in error.errors(include_context=False, include_url=False)
            ]
        ) from None


def register_goals(router: APIRouter, store: GoalStore) -> None:
    @router.get("/v1/goals")
    def list_goals() -> list[GoalOut]:
        return store.list()

    @router.post("/v1/goals", status_code=201)
    def create_goal(body: GoalSpec) -> GoalOut:
        return _write(lambda: store.create(body))

    @router.get("/v1/goals/{goal_id}")
    def get_goal(goal_id: str) -> GoalOut:
        return _get(store.get(goal_id), "Goal")

    @router.patch("/v1/goals/{goal_id}")
    def update_goal(goal_id: str, body: GoalPatch) -> GoalOut:
        return _get(_write(lambda: store.patch(goal_id, body)), "Goal")

    @router.delete("/v1/goals/{goal_id}", status_code=204)
    def delete_goal(goal_id: str) -> Response:
        try:
            if not store.delete(goal_id):
                raise HTTPException(404, detail="Goal not found")
        except GoalHasChildrenError:
            raise HTTPException(
                409, detail="Detach or remove this goal's subgoals first."
            ) from None
        except GoalInUseError:
            raise HTTPException(
                409, detail="Unlink or remove this goal's schedules first."
            ) from None
        return Response(status_code=204)


class ScheduleFilter(BaseModel):
    goal_id: str | None = None


async def _change[T](changed: asyncio.Event, operation: Callable[[], T]) -> T:
    loop = asyncio.get_running_loop()

    def commit() -> T:
        result = _write(operation)
        if bool(result):
            # Notify from the worker after SQLite commits, even if the request
            # was cancelled while waiting for the worker to finish.
            loop.call_soon_threadsafe(changed.set)
        return result

    return await asyncio.to_thread(commit)


def _provider_error(provider: str, configured: EngineProviderName) -> RequestValidationError:
    """The 422 for a schedule pinned to a provider maxd does not run."""
    if configured == "scripted":
        message = "Max runs scripted, which cannot run schedules."
    else:
        message = f"This schedule needs {provider}; Max runs {configured}. Use {configured}."
    return RequestValidationError(
        [{"type": "value_error", "loc": ("body", "provider"), "msg": message}]
    )


def _create_spec(body: ScheduleCreate, configured: EngineProviderName) -> ScheduleCreate:
    """Pin a new schedule to the configured provider, or refuse it.

    A body that omits ``provider`` gets the configured one; a body that
    names another provider is refused, so a schedule that can never run
    is never stored.
    """
    if "provider" not in body.model_fields_set:
        if configured == "scripted":
            raise _provider_error(body.provider, configured)
        return body.model_copy(update={"provider": configured})
    if body.provider != configured:
        raise _provider_error(body.provider, configured)
    return body


def _check_patch(body: SchedulePatch, configured: EngineProviderName) -> None:
    """Refuse a patch that pins the schedule to another provider.

    A patch that does not set ``provider`` still applies to a stored
    schedule whose provider no longer matches, so it can be paused.
    """
    if body.provider is not None and body.provider != configured:
        raise _provider_error(body.provider, configured)


async def _out(
    schedule: ScheduleOut,
    configured: EngineProviderName,
    hook_secrets: HookSecretStore,
) -> ScheduleOut:
    """The schedule as read, with blocked and hook state computed now.

    ``hook_enabled`` asks the secret store whether an item exists,
    never for its value. A store failure reads as off and logs,
    rather than failing every schedule read over the Keychain.
    """
    try:
        hook_enabled = await hook_secrets.exists(schedule.id)
    except HookSecretError as error:
        _LOG.warning(
            "hook_secret_unavailable",
            extra={"schedule_id": schedule.id, "reason": error.reason},
        )
        hook_enabled = False
    return schedule.model_copy(
        update={
            "blocked": schedule_blocked(schedule, configured),
            "hook_enabled": hook_enabled,
        }
    )


async def _apply_schedule_patch(
    store: ScheduleStore,
    changed: asyncio.Event,
    schedule_id: str,
    body: SchedulePatch,
    proof: DeviceProof | None,
    clock: Clock,
) -> ScheduleOut | None:
    """Apply a schedule PATCH, proving a Full Auto change; maps failures."""
    try:
        return await _change(
            changed,
            lambda: store.patch_with_proof(schedule_id, body, proof, clock.now()),
        )
    except DeviceProofError as error:
        # Every proof failure answers the same 403; the reason goes
        # only to the structured log, never to the client.
        _LOG.info("schedule_proof_rejected", extra={"reason": str(error)})
        raise HTTPException(
            status_code=403,
            detail={
                "code": "needs_device_proof",
                "error": "Changing this Full Auto schedule needs proof on this device.",
            },
        ) from None
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail="A loosening changes only the approval mode.",
        ) from None


def register_schedules(
    router: APIRouter,
    store: ScheduleStore,
    changed: asyncio.Event,
    clock: Clock,
    configured_provider: EngineProviderName,
    owner_zone: Callable[[], str],
    schedule_deleted: Callable[[str], Awaitable[None]],
    hook_secrets: HookSecretStore,
    hook_lock: asyncio.Lock,
    on_hold_release: Callable[[], None] | None = None,
    *,
    run_now: Callable[[str], RunNowCall],
) -> None:
    @router.get("/v1/schedules")
    async def list_schedules(
        filters: Annotated[ScheduleFilter, Query()],
    ) -> list[ScheduleOut]:
        schedules = await asyncio.to_thread(store.list, filters.goal_id)
        return list(
            await asyncio.gather(
                *(_out(schedule, configured_provider, hook_secrets) for schedule in schedules)
            )
        )

    # The hold routes come before /v1/schedules/{schedule_id}: "hold"
    # would otherwise read as a schedule id.
    @router.get("/v1/schedules/hold")
    def get_scheduler_hold() -> SchedulerHoldOut:
        return store.scheduler_hold()

    @router.put("/v1/schedules/hold")
    async def set_scheduler_hold(body: SchedulerHoldIn) -> SchedulerHoldOut:
        result = await _change(changed, lambda: store.set_scheduler_hold(body.paused))
        if not result.paused and on_hold_release is not None:
            # Releasing the hold resumes what it held back: schedules that
            # waited their turn, and scheduled runs already queued in a home
            # chat (review 400, item 1).
            on_hold_release()
        return result

    @router.post("/v1/schedules", status_code=201)
    async def create_schedule(
        body: ScheduleCreate,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> ScheduleOut:
        spec = _create_spec(body, configured_provider)
        if "timezone" not in spec.model_fields_set:
            # A body without a zone is read in the owner's, so "every morning
            # at 8" does not become 08:00 UTC.
            try:
                zone = owner_zone()
            except LocalTimeUnavailable as error:
                raise HTTPException(503, detail=str(error)) from None
            spec = spec.model_copy(update={"timezone": zone})
        proof = (
            DeviceProof(device_id, spec.proof.challenge_id, spec.proof.signature)
            if spec.proof is not None
            else None
        )
        try:
            created = await _change(
                changed,
                lambda: store.create_with_proof(
                    ScheduleSpec.model_validate(spec.model_dump(exclude={"proof", "id"})),
                    proof,
                    clock.now(),
                    None if spec.id is None else spec.id.hex,
                ),
            )
        except ScheduleIntentTakenError:
            raise HTTPException(409, detail="This create id names another schedule.") from None
        except DeviceProofError as error:
            # Every proof failure answers the same 403; the reason goes
            # only to the structured log, never to the client.
            _LOG.info("schedule_create_proof_rejected", extra={"reason": str(error)})
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "needs_device_proof",
                    "error": "Creating a Full Auto schedule needs proof on this device.",
                },
            ) from None
        return await _out(created, configured_provider, hook_secrets)

    @router.get("/v1/schedules/{schedule_id}")
    async def get_schedule(schedule_id: str) -> ScheduleOut:
        record = await asyncio.to_thread(store.get, schedule_id)
        return await _out(_get(record, "Schedule"), configured_provider, hook_secrets)

    @router.patch("/v1/schedules/{schedule_id}")
    async def update_schedule(
        schedule_id: str,
        body: SchedulePatch,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> ScheduleOut:
        _check_patch(body, configured_provider)
        proof = (
            DeviceProof(device_id, body.proof.challenge_id, body.proof.signature)
            if body.proof is not None
            else None
        )
        async with hook_lock:
            # A hook armed without proof must not survive a switch to
            # Full Auto (review-511-r2 finding 3).
            await disarm_before_loosening(store, hook_secrets, schedule_id, body)
            record = await _apply_schedule_patch(store, changed, schedule_id, body, proof, clock)
        return await _out(_get(record, "Schedule"), configured_provider, hook_secrets)

    @router.post("/v1/schedules/{schedule_id}/run", status_code=202)
    async def run_schedule_now(schedule_id: str) -> ScheduleRunNowOut:
        schedule = await asyncio.to_thread(store.get, schedule_id)
        if schedule is None:
            raise HTTPException(404, detail="Schedule not found")
        if not schedule.enabled:
            raise _refuse(409, "schedule_disabled", "This schedule is switched off.")
        if schedule_blocked(schedule, configured_provider) is not None:
            raise _refuse(
                409, "schedule_blocked", "This schedule cannot run on the configured provider."
            )
        try:
            held = (await asyncio.to_thread(store.scheduler_hold)).paused
        except Exception:
            # An unreadable hold counts as on, as in the scheduler.
            held = True
        if held:
            raise _refuse(409, "scheduler_held", "Schedules are on hold.")
        try:
            call = run_now(schedule_id)
        except EngineClosing as error:
            if isinstance(error, EngineErasing):
                raise _refuse(503, ERASE_IN_PROGRESS, ERASING_MESSAGE) from None
            raise _refuse(503, "engine_stopping", "Max is stopping.") from None
        if call.outcome == "dropped":
            raise _refuse(409, "schedule_changed", "This schedule changed; try again.")
        state: Literal["started", "queued"] = "started" if call.outcome == "started" else "queued"
        return ScheduleRunNowOut(
            run_id=call.run_id,
            conversation_id=call.conversation_id,
            schedule_id=schedule_id,
            state=state,
        )

    @router.get("/v1/schedules/{schedule_id}/runs")
    async def list_schedule_runs(
        schedule_id: str,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> list[ScheduleRunOut]:
        if await asyncio.to_thread(store.get, schedule_id) is None:
            raise HTTPException(404, detail="Schedule not found")
        runs = await asyncio.to_thread(
            RunStore(store.database_path).list_for_schedule, schedule_id, limit
        )
        return [
            ScheduleRunOut(
                id=run.id,
                status=cast(ChatRunState, run.status),
                created_at=run.created_at,
                finished_at=run.finished_at,
            )
            for run in runs
        ]

    @router.delete("/v1/schedules/{schedule_id}", status_code=204)
    async def delete_schedule(schedule_id: str) -> Response:
        if not await _change(changed, lambda: store.delete(schedule_id)):
            raise HTTPException(404, detail="Schedule not found")
        # The hook secret must not outlive its schedule.
        await schedule_deleted(schedule_id)
        return Response(status_code=204)


def register_local_claude_schedule(
    router: APIRouter,
    store: ScheduleStore,
    changed: asyncio.Event,
    configured: EngineProviderName,
    hook_secrets: HookSecretStore,
) -> None:
    """Expose the optional model write on the local Mac listener only."""

    @router.put(
        "/v1/schedules/{schedule_id}/claude",
        dependencies=[Depends(require_api_version)],
    )
    async def put_schedule_choice(
        schedule_id: str,
        body: ScheduleClaudeChoice,
        _local: Annotated[Device, Depends(require_local_device)],
    ) -> ScheduleOut:
        try:
            record = await _change(changed, lambda: store.set_claude_choice(schedule_id, body))
        except UnsupportedScheduleModelError:
            raise HTTPException(409, detail="This schedule does not use Claude.") from None
        return await _out(_get(record, "Schedule"), configured, hook_secrets)
