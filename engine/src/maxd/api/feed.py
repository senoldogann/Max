"""Device-authenticated feed: finished work, the prompt, and Generate.
Prompt/generate are additive behind ``feed_generate`` (task 659), API 3."""

from typing import Annotated, Self, cast

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from maxd.api.not_started import not_started
from maxd.api.responses import ChatRunState, CreatedRun
from maxd.api.run_launch import RunLauncher
from maxd.engine_closing import EngineClosing
from maxd.run_error_detail import RunErrorDetail
from maxd.store import RunStore
from maxd.store.feed import (
    FeedStatus,
    FeedTitleKind,
    list_feed,
    read_feed_prompt,
    write_feed_prompt,
)

MAX_FEED_PROMPT_LENGTH = 100_000  # characters, as one message


class FeedItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    schedule_id: str
    title: str
    title_kind: FeedTitleKind
    summary: str
    status: FeedStatus
    finished_at: str
    conversation_id: str
    error_code: str | None
    error_detail: RunErrorDetail | None
    picture_id: str | None = Field(default=None, exclude_if=lambda value: value is None)


class FeedPromptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    prompt: str | None
    updated_at: str | None


class FeedPromptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str | None = Field(max_length=MAX_FEED_PROMPT_LENGTH)

    @model_validator(mode="after")
    def _not_blank(self) -> Self:
        if self.prompt is not None and not self.prompt.strip():
            raise ValueError("Write a feed prompt, or send null to clear it.")
        return self


def _refused(code: str, error: str, run_id: str | None = None) -> HTTPException:
    detail = {"code": code, "error": error, **({"run_id": run_id} if run_id else {})}
    return HTTPException(status_code=409, detail=detail)


def register_feed(router: APIRouter, launcher: RunLauncher) -> None:
    database_path = launcher.settings.database_path

    @router.get("/v1/feed")
    def feed(limit: Annotated[int, Query(ge=1, le=200)]) -> list[FeedItemOut]:
        return [FeedItemOut.model_validate(item) for item in list_feed(database_path, limit)]

    @router.get("/v1/feed/prompt")
    def get_feed_prompt() -> FeedPromptOut:
        return FeedPromptOut.model_validate(read_feed_prompt(database_path))

    @router.put("/v1/feed/prompt")
    def put_feed_prompt(body: FeedPromptIn) -> FeedPromptOut:
        # A prompt written while the owner's erase runs would survive
        # it; refused with the runs, for the same reason (task 386).
        try:
            launcher.refuse_when_closing()
        except EngineClosing as error:
            raise not_started(error) from None
        return FeedPromptOut.model_validate(write_feed_prompt(database_path, body.prompt))

    @router.post("/v1/feed/generate", status_code=201)
    async def generate_feed() -> CreatedRun:
        try:
            outcome, run_id = launcher.generate_feed()
        except EngineClosing as error:
            raise not_started(error) from None
        if outcome == "no_prompt":
            raise _refused("feed_prompt_missing", "Set a feed prompt first, then generate.")
        if outcome == "already_running":
            raise _refused(
                "feed_generate_running", "A feed post is already being generated.", run_id
            )
        if outcome == "stopping" or run_id is None:
            raise _refused(
                "feed_generate_stopping",
                "Max is stopping everything. Generate again once it has finished.",
            )
        run = RunStore(database_path).get_run(run_id)
        state = cast(ChatRunState, run.status) if run else None
        return CreatedRun(run_id=run_id, run_state=state)
