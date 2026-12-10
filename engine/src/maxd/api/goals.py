"""Device-authenticated CRUD for goals and schedules."""

import asyncio
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError

from maxd.schedules.models import (
    GoalOut,
    GoalPatch,
    GoalSpec,
    ScheduleOut,
    SchedulePatch,
    ScheduleSpec,
)
from maxd.schedules.scheduler import Clock
from maxd.store.goals import GoalInUseError, GoalStore, ScheduleStore, UnknownGoalError


def _get[T](record: T | None, what: str) -> T:
    if record is None:
        raise HTTPException(404, detail=f"{what} not found")
    return record


def _write[T](operation: Callable[[], T]) -> T:
    try:
        return operation()
    except UnknownGoalError:
        raise RequestValidationError(
            [{"type": "value_error", "loc": ("body", "goal_id"), "msg": "Goal not found."}]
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
        return store.create(body)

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


def register_schedules(
    router: APIRouter, store: ScheduleStore, changed: asyncio.Event, clock: Clock
) -> None:
    @router.get("/v1/schedules")
    def list_schedules(filters: Annotated[ScheduleFilter, Query()]) -> list[ScheduleOut]:
        return store.list(filters.goal_id)

    @router.post("/v1/schedules", status_code=201)
    async def create_schedule(body: ScheduleSpec) -> ScheduleOut:
        return await _change(changed, lambda: store.create(body, clock.now()))

    @router.get("/v1/schedules/{schedule_id}")
    def get_schedule(schedule_id: str) -> ScheduleOut:
        return _get(store.get(schedule_id), "Schedule")

    @router.patch("/v1/schedules/{schedule_id}")
    async def update_schedule(schedule_id: str, body: SchedulePatch) -> ScheduleOut:
        record = await _change(changed, lambda: store.patch(schedule_id, body, clock.now()))
        return _get(record, "Schedule")

    @router.delete("/v1/schedules/{schedule_id}", status_code=204)
    async def delete_schedule(schedule_id: str) -> Response:
        if not await _change(changed, lambda: store.delete(schedule_id)):
            raise HTTPException(404, detail="Schedule not found")
        return Response(status_code=204)
