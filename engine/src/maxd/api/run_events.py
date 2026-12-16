"""Resumable run events on the device API."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import EventSourceResponse
from fastapi.sse import ServerSentEvent

from maxd.api.approval_events import ApprovalRequestedEvent
from maxd.api.auth import device_sessions, require_device_token
from maxd.api.responses import RunEventOut, StartedEvent, run_event_from_json
from maxd.api.run_launch import RunLauncher
from maxd.approvals.full_text import supports_full_text
from maxd.run_watchers import RunWatchers
from maxd.step_refused import ArchivedStepRefused, refused_display_fields, replay_step_refused
from maxd.store import RunStore
from maxd.store.run_wake import RunChangeWaiter
from maxd.tool_steps import step_display_fields

# Writers wake readers in-process; this poll is only the fallback for a
# change another process committed, so it no longer runs 20x a second
# per subscriber on the event loop.
POLL_INTERVAL_SECONDS = 1.0

#: The event types after which a run's stream ends.
TERMINAL_TYPES: tuple[str, ...] = ("done", "error")

#: Event types the engine stores for itself and never publishes on the
#: device stream: a ``recovery_step`` feeds the run's own retry and tone
#: rules. The stream skips them (and still advances past their ids), so a
#: stored internal event never fails a device's read of the run.
INTERNAL_TYPES: frozenset[str] = frozenset({"recovery_step"})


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
    watchers: RunWatchers,
    full_text_supported: bool = False,
    launcher: RunLauncher | None = None,
) -> AsyncIterator[tuple[int | None, RunEventOut]]:
    """Yield persisted events after ``last_event_id``, then new ones live.

    The stream ends after the run's ``done`` or ``error`` event. Because
    events are persisted before they are sent, resuming from an id replays
    exactly the events after it, with no gaps and no repeats. A device that
    reaches a run's end is recorded, so the ended run does not push its
    reply to a screen that already shows it.
    """
    run_store = RunStore(database_path)
    sent_id = last_event_id
    needs_start = include_started and last_event_id == 0
    while not revoked.is_set():
        # Register before reading: a commit that lands while the batch
        # is read still wakes the wait below instead of sleeping past it.
        with RunChangeWaiter(database_path, run_id) as waiter:
            status, started, events = await asyncio.to_thread(
                run_store.stream_batch, run_id, sent_id
            )
            if (
                needs_start
                and started
                and status == "running"
                and launcher
                and not launcher.is_active(run_id)
            ):
                # An HTTP claim can commit before the launcher owns it.
                # A concurrent shutdown or stop may give it back instead.
                async with launcher.stops.admissions:
                    status, started, events = await asyncio.to_thread(
                        run_store.stream_batch, run_id, sent_id
                    )
            if revoked.is_set() or status is None:
                return
            if needs_start and started:
                yield None, StartedEvent(type="started")
                needs_start = False
            for event in events:
                if revoked.is_set():
                    return
                if event.type in INTERNAL_TYPES:
                    sent_id = event.id
                    continue
                data = event.data
                if event.type == "tool_step":
                    data, _ = step_display_fields(data)
                elif event.type == "step_refused":
                    refusal = replay_step_refused(data)
                    if isinstance(refusal, ArchivedStepRefused):
                        data = refused_display_fields(refusal)
                parsed = run_event_from_json(data)
                if isinstance(parsed, ApprovalRequestedEvent) and not full_text_supported:
                    # An older app never sees full_text and keeps the
                    # excerpt row it shows today (task 361).
                    parsed.full_text = None
                yield event.id, parsed
                sent_id = event.id
                if event.type in TERMINAL_TYPES:
                    watchers.delivered(run_id)
                    return
            if status in TERMINAL_TYPES:
                watchers.delivered(run_id)
                return
            await _wait(waiter, revoked)


async def _wait(waiter: RunChangeWaiter, revoked: asyncio.Event) -> None:
    """Sleep until the run changes, the device is revoked, or the fallback."""
    change = asyncio.ensure_future(waiter.wait(POLL_INTERVAL_SECONDS))
    revocation = asyncio.ensure_future(revoked.wait())
    try:
        await asyncio.wait({change, revocation}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        change.cancel()
        revocation.cancel()


def register_run_events(protected: APIRouter, launcher: RunLauncher, watchers: RunWatchers) -> None:
    """Register the resumable SSE route for run events."""
    run_store = RunStore(launcher.settings.database_path)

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
        with device_sessions(request).watch(device_id) as revoked, watchers.watching(run_id):
            async for event_id, event in _stream_run_events(
                launcher.settings.database_path,
                run_id,
                last_event_id,
                revoked,
                include_started,
                watchers,
                supports_full_text(request.headers),
                launcher,
            ):
                yield ServerSentEvent(
                    data=event,
                    event=event.type,
                    id=str(event_id) if event_id is not None else None,
                )
