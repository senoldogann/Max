"""Resumable run events on the device API."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import EventSourceResponse
from fastapi.sse import ServerSentEvent

from maxd.api.auth import device_sessions, require_device_token
from maxd.api.responses import RunEventOut, StartedEvent, run_event_from_json
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.chat_queue import chat_started

POLL_INTERVAL_SECONDS = 0.05


def _parse_last_event_id(request: Request) -> int:
    """Read the resume offset from ``Last-Event-ID``; 0 when absent.

    A present header that is not a non-negative integer is a client error:
    silently resuming from 0 would replay events the client already saw.
    """
    raw = request.headers.get("last-event-id", "")
    if not raw:
        return 0
    try:
        value = int(raw)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Last-Event-ID must be a non-negative integer",
        ) from None
    if value < 0:
        raise HTTPException(
            status_code=400,
            detail="Last-Event-ID must be a non-negative integer",
        )
    return value


async def _stream_run_events(
    database_path: Path,
    run_id: str,
    last_event_id: int,
    revoked: asyncio.Event,
    include_started: bool,
) -> AsyncIterator[tuple[int | None, RunEventOut]]:
    """Yield persisted events after ``last_event_id``, then new ones live.

    The stream ends after the run's ``done`` or ``error`` event. Because
    events are persisted before they are sent, resuming from an id replays
    exactly the events after it, with no gaps and no repeats.
    """
    run_store = RunStore(database_path)
    sent_id = last_event_id
    needs_start = include_started and last_event_id == 0
    while not revoked.is_set():
        # Read status first: if the terminal commit lands during this iteration,
        # either the event is already readable or the next poll will see it.
        run = run_store.get_run(run_id)
        if needs_start and chat_started(database_path, run_id):
            yield None, StartedEvent(type="started")
            needs_start = False
        for event in run_store.list_events(run_id, sent_id):
            if revoked.is_set():
                return
            yield event.id, run_event_from_json(event.data)
            sent_id = event.id
            if event.type in ("done", "error"):
                return
        if run is not None and run.status in ("done", "error"):
            return
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


def register_run_events(protected: APIRouter, run_store: RunStore, settings: Settings) -> None:
    """Register the resumable SSE route for run events."""

    def _resolve_resume(request: Request, run_id: str) -> int:
        """Resolve the run and resume offset before streaming starts.

        A dependency, so a missing run or an invalid ``Last-Event-ID``
        fails with a plain error response instead of a broken stream: the
        generator endpoint below only starts iterating once this returns.
        """
        if run_store.get_run(run_id) is None:
            raise HTTPException(status_code=404, detail="run not found")
        return _parse_last_event_id(request)

    @protected.get(
        "/v1/runs/{run_id}/events",
        response_class=EventSourceResponse,
        responses={
            200: {
                "model": RunEventOut,
                "description": (
                    "Run events as server-sent events. Each frame's data is "
                    "one RunEventOut, discriminated on ``type``; the frame "
                    "id is the event's monotonic id, so a dropped connection "
                    "resumes from ``Last-Event-ID``."
                ),
            },
            400: {
                "description": "Last-Event-ID is not a non-negative integer.",
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "properties": {"detail": {"type": "string"}},
                        }
                    }
                },
            },
        },
    )
    async def run_events(
        request: Request,
        run_id: str,
        last_event_id: Annotated[int, Depends(_resolve_resume)],
        device_id: Annotated[int, Depends(require_device_token)],
        include_started: bool = False,
    ) -> AsyncIterator[ServerSentEvent]:
        with device_sessions(request).watch(device_id) as revoked:
            async for event_id, event in _stream_run_events(
                settings.database_path, run_id, last_event_id, revoked, include_started
            ):
                yield ServerSentEvent(
                    data=event, event=event.type, id=str(event_id) if event_id is not None else None
                )
