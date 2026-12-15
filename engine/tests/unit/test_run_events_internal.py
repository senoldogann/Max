"""The device event stream skips the engine's internal run events."""

import asyncio
from pathlib import Path

from maxd.api.responses import DoneEvent, TextDeltaEvent
from maxd.api.run_events import (
    _stream_run_events,  # pyright: ignore[reportPrivateUsage]
)
from maxd.providers.events import Done, RecoveryStep, TextDelta
from maxd.run_watchers import RunWatchers
from maxd.store import RunStore
from maxd.store.conversations import ConversationStore
from support.waits import HANG_GUARD_SECONDS


async def _read_all(database_path: Path, run_id: str) -> list[object]:
    events: list[object] = []
    stream = _stream_run_events(database_path, run_id, 0, asyncio.Event(), False, RunWatchers())
    async for _, event in stream:
        events.append(event)
    return events


def test_a_stored_recovery_step_does_not_break_the_device_stream(tmp_path: Path) -> None:
    """Found on the owner's test iPhone (2026-12-15): a run that stored a
    ``recovery_step`` made every read of its event stream raise, so the
    phone said the Mac was not answering and showed only the final reply."""
    database_path = tmp_path / "maxd.sqlite"
    conversation = ConversationStore(database_path).create_conversation(None)
    runs = RunStore(database_path)
    run = runs.create_run(conversation.id)
    runs.append_event(run.id, TextDelta("looking"))
    runs.append_event(run.id, RecoveryStep("step-1", "desktop", True))
    runs.append_event(run.id, TextDelta(" done"))
    runs.append_event(run.id, Done())

    events = asyncio.run(asyncio.wait_for(_read_all(database_path, run.id), HANG_GUARD_SECONDS))

    assert [type(e) for e in events] == [TextDeltaEvent, TextDeltaEvent, DoneEvent]
