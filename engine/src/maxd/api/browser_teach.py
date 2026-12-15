"""Device status and Mac-only controls for the owner-operated recording tab."""

from collections.abc import Awaitable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, Field

from maxd.api.auth import require_api_version, require_device, require_local_device
from maxd.api.not_started import erasing_refusal
from maxd.browser.driver.types import BrowserDriverError
from maxd.browser.replay_recipe import ACTION_NAME
from maxd.browser.teach_service import (
    TeachConflict,
    TeachErasing,
    TeachInvalidRecipe,
    TeachService,
    TeachState,
    TeachUnavailable,
)
from maxd.store.tokens import Device

TEACH_FEATURE = "browser_teach"
_LESSON = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class TeachLessonBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lesson_id: _LESSON


class TeachSaveBody(TeachLessonBody):
    name: str = Field(pattern=ACTION_NAME)


async def _perform(action: Awaitable[TeachState]) -> TeachState:
    try:
        return await action
    except TeachConflict as error:
        raise HTTPException(409, detail=str(error)) from error
    except TeachErasing as error:
        raise erasing_refusal() from error
    except TeachInvalidRecipe as error:
        raise HTTPException(422, detail="This browser lesson could not be saved.") from error
    except (TimeoutError, BrowserDriverError, PlaywrightError, OSError, TeachUnavailable) as error:
        # Browser errors can carry the page address or page content.
        raise HTTPException(503, detail="The browser lesson is unavailable.") from error


def register_browser_teach(
    protected: APIRouter, local: APIRouter, teach: TeachService, enabled: bool
) -> None:
    def available() -> None:
        if not enabled:
            raise HTTPException(404, detail="Browser lessons are not available.")

    @protected.get("/v1/browser-teach")
    async def status(device: Annotated[Device, Depends(require_device)]) -> TeachState:
        available()
        state = teach.state()
        if device.kind == "local":
            return state
        return state.model_copy(update={"lesson_id": None, "review": ()})

    controls = APIRouter(
        dependencies=[
            Depends(require_api_version),
            Depends(require_local_device),
            Depends(available),
        ]
    )

    @controls.post("/v1/browser-teach/start")
    async def start() -> TeachState:
        return await _perform(teach.start())

    @controls.post("/v1/browser-teach/stop")
    async def stop(body: TeachLessonBody) -> TeachState:
        return await _perform(teach.stop(body.lesson_id))

    @controls.post("/v1/browser-teach/discard")
    async def discard(body: TeachLessonBody) -> TeachState:
        return await _perform(teach.discard(body.lesson_id))

    @controls.post("/v1/browser-teach/save")
    async def save(body: TeachSaveBody) -> TeachState:
        return await _perform(teach.save(body.lesson_id, body.name))

    local.include_router(controls)
