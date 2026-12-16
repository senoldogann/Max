"""Owner-facing suggestions: generation never dispatches an action."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool

from maxd.agent.local_time import LocalTimeUnavailable
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.not_started import not_started
from maxd.api.responses import CreatedRun
from maxd.api.run_launch import RunLauncher
from maxd.engine_closing import EngineClosing, EngineErasing
from maxd.erase_generation import ERASE_GENERATION
from maxd.ideas.models import StoredIdea
from maxd.ideas.push_settings import IdeaPushSettings
from maxd.ideas.routine import MORNING_SUMMARY_VARIANTS
from maxd.ideas.store import IdeaStoreError
from maxd.response_model import ResponseModel
from maxd.schedules.models import ProviderName as ScheduleProviderName
from maxd.schedules.models import ScheduleSpec
from maxd.settings import ProviderName as EngineProviderName
from maxd.store.chat_queue import accept_new_chat
from maxd.store.goals import ScheduleStore

_LOG = logging.getLogger(__name__)


class DailyIdeaNotificationSettingsOut(ResponseModel):
    enabled: bool


class DailyIdeaNotificationSettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


class IdeaOut(BaseModel):
    id: str
    title: str
    why: str
    kind: Literal["chat", "schedule"]
    prompt: str
    cron: str | None
    created_at: AwareDatetime
    emoji: str | None = Field(default=None, exclude_if=lambda value: value is None)


class AcceptedChatIdea(BaseModel):
    kind: Literal["chat"]
    conversation_id: str
    run_id: str


class AcceptedScheduleIdea(BaseModel):
    kind: Literal["schedule"]
    schedule_id: str


class UnsupportedScheduleProviderError(ValueError):
    """The engine provider cannot run schedules (the scripted test provider)."""


def schedule_provider(provider: EngineProviderName) -> ScheduleProviderName:
    """Map the engine provider to the provider stored on a schedule.

    The scripted test provider is refused: a scheduled run would consume
    script turns out of order and break the e2e script's determinism.
    """
    match provider:
        case "claude-subscription" | "opencode-go":
            return provider
        case "scripted":
            raise UnsupportedScheduleProviderError(
                "The scripted test provider cannot run schedules."
            )


def _out(idea: StoredIdea) -> IdeaOut:
    spec = idea.spec
    return IdeaOut(
        id=idea.id,
        title=spec.title,
        why=spec.why,
        kind=spec.kind,
        prompt=spec.prompt,
        cron=spec.cron if spec.kind == "schedule" else None,
        created_at=idea.created_at,
        emoji=spec.emoji,
    )


async def _off_loop[T](operation: Callable[[], T]) -> T:
    """Run one idea-file operation on a worker thread; its fsync never blocks the loop."""
    try:
        return await asyncio.to_thread(operation)
    except (OSError, IdeaStoreError):
        raise HTTPException(503, detail="Ideas are unavailable.") from None


def _accept(
    ideas: IdeaGeneration,
    idea: StoredIdea,
    schedules: ScheduleStore,
    changed: asyncio.Event,
) -> AcceptedChatIdea | AcceptedScheduleIdea:
    spec = idea.spec
    launcher = ideas.launcher
    if spec.kind == "schedule":
        launcher.refuse_when_closing()
        try:
            provider = schedule_provider(launcher.settings.provider)
        except UnsupportedScheduleProviderError:
            raise HTTPException(
                503, detail="The scripted test provider cannot run schedules."
            ) from None
        schedule = schedules.create(
            ScheduleSpec(
                prompt=spec.prompt,
                kind="cron",
                cron=spec.cron,
                timezone=idea.timezone,
                provider=provider,
                approval_mode="ask_risky",
                enabled=False,
            ),
            ideas.clock.now(),
        )
        changed.set()
        return AcceptedScheduleIdea(kind="schedule", schedule_id=schedule.id)

    if launcher.provider is None:
        raise HTTPException(503, detail="No provider is available.")
    # One transaction opens the chat and queues the prompt; once it commits
    # the idea is dispatched, so _accept never half-creates a chat.
    conversation_id, run_id = _new_chat(launcher, spec.title, spec.prompt)
    return AcceptedChatIdea(kind="chat", conversation_id=conversation_id, run_id=run_id)


def _new_chat(launcher: RunLauncher, title: str, text: str) -> tuple[str, str]:
    """Open a chat with its first message queued, then advance it.

    The chat, message and queued run commit in one transaction before
    anything can fail here; a failure while claiming that run is not a
    failed dispatch: a transient store error while claiming it is
    retried on the advance schedule; any other failure is logged, and
    the committed ids are still returned. Refusing to close happens
    before the commit, so a restarting engine creates nothing.
    """
    launcher.refuse_when_closing()
    conversation_id, run_id = accept_new_chat(
        launcher.settings.database_path, title, text, launcher.settings.provider
    )
    try:
        launcher.advances.advance(conversation_id)
    except Exception as error:
        _LOG.error(
            "accepted_chat_advance_failed",
            extra={
                "run_id": run_id,
                "conversation_id": conversation_id,
                "error_type": type(error).__name__,
            },
            exc_info=error,
        )
    return conversation_id, run_id


def _register_daily_idea_settings(
    router: APIRouter, ideas: IdeaGeneration, push: IdeaPushSettings
) -> None:
    @router.get("/v1/settings/daily-ideas")
    def daily_idea_notification_settings() -> DailyIdeaNotificationSettingsOut:
        return DailyIdeaNotificationSettingsOut(enabled=push.enabled())

    @router.put("/v1/settings/daily-ideas", status_code=204)
    def set_daily_idea_notification_settings(body: DailyIdeaNotificationSettingsBody) -> Response:
        with ideas.store.locked():
            push.set_enabled(body.enabled, ideas.clock.now())
        return Response(status_code=204)


def _respond_to_idea(ideas: IdeaGeneration, push: IdeaPushSettings, read_at: int) -> None:
    with ideas.store.locked():
        if not ERASE_GENERATION.moved_since(read_at):
            try:
                push.responded(ideas.clock.now())
            except sqlite3.Error:
                _LOG.exception("idea_notification_response_unrecorded")


def register_ideas(
    router: APIRouter, ideas: IdeaGeneration, schedules: ScheduleStore, changed: asyncio.Event
) -> None:
    push = IdeaPushSettings(ideas.launcher.settings.database_path)
    _register_daily_idea_settings(router, ideas, push)

    async def take(idea_id: str) -> StoredIdea:
        idea = await _off_loop(lambda: ideas.store.take(idea_id, MORNING_SUMMARY_VARIANTS))
        if idea is None:
            raise HTTPException(404, detail="Idea not found.")
        return idea

    @router.get("/v1/ideas")
    async def list_ideas() -> list[IdeaOut]:
        return [_out(item) for item in await _off_loop(ideas.store.list_open)]

    @router.post("/v1/ideas/refresh", status_code=202)
    async def refresh_ideas() -> CreatedRun:
        try:
            run_id = await ideas.refresh(ideas.clock.now())
        except EngineClosing as error:
            raise not_started(error) from None
        except (OSError, IdeaStoreError):
            raise HTTPException(503, detail="Ideas are unavailable.") from None
        except LocalTimeUnavailable as error:
            raise HTTPException(503, detail=str(error)) from None
        if run_id is None:
            raise HTTPException(503, detail="No provider is available.")
        return CreatedRun(run_id=run_id)

    @router.post("/v1/ideas/{idea_id}/dismiss", status_code=204)
    async def dismiss_idea(idea_id: str) -> Response:
        read_at = ERASE_GENERATION.current()
        if await _off_loop(lambda: ideas.store.dismiss(idea_id)) is None:
            raise HTTPException(404, detail="Idea not found.")
        await _off_loop(lambda: _respond_to_idea(ideas, push, read_at))
        return Response(status_code=204)

    @router.post("/v1/ideas/{idea_id}/accept")
    async def accept_idea(idea_id: str) -> AcceptedChatIdea | AcceptedScheduleIdea:
        # No idea accept while the owner's erase runs: the idea it would take
        # belongs to the data being removed (recheck-386-r3).
        try:
            ideas.launcher.erase_gate.refuse()
        except EngineErasing as error:
            raise not_started(error) from None
        read_at = ERASE_GENERATION.current()
        idea = await take(idea_id)
        if ERASE_GENERATION.moved_since(read_at):
            # The erase removed the ideas this accept took from; never restore
            # or dispatch an erased idea.
            raise HTTPException(404, detail="Idea not found.")
        try:
            accepted = _accept(ideas, idea, schedules, changed)
        except EngineClosing as error:
            await _off_loop(lambda: ideas.store.restore(idea, MORNING_SUMMARY_VARIANTS, read_at))
            raise not_started(error) from None
        except Exception:
            await _off_loop(lambda: ideas.store.restore(idea, MORNING_SUMMARY_VARIANTS, read_at))
            raise
        await _off_loop(lambda: _respond_to_idea(ideas, push, read_at))
        return accepted
