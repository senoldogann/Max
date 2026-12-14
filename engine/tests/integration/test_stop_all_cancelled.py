"""A stop everything whose request is cancelled, on the path that cancels it.

Task 470. In production the request is cancelled by a shutdown: uvicorn
cancels the requests still running after its grace period, and the lifespan
then closes the launcher. These tests take that path, and the failure nobody
is left to receive. Real SQLite, gates on events, no sleeps.
"""

import asyncio
import gc
import logging
from pathlib import Path

import pytest
from pytest import LogCaptureFixture, MonkeyPatch

from maxd.api import run_launch
from maxd.store import ConversationStore, Run, RunStore
from support.run_stop import (
    HeldProvider,
    TryEndGate,
    entered,
    run_events,
    stop_launcher,
    stop_limits,
    stop_settings,
)
from support.waits import HANG_GUARD_SECONDS


class _StopAllFailureLog(logging.Handler):
    """Counts ``stop_all_failed`` records and sets an event at the first."""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.seen = asyncio.Event()
        self.count = 0

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage() == "stop_all_failed":
            self.count += 1
            self.seen.set()


def _accept(launcher: run_launch.RunLauncher, conversation_id: str, text: str) -> str:
    run_id = launcher.interactive(conversation_id, text, None, ())
    assert run_id is not None
    return run_id


def test_a_shutdown_that_cancels_stop_all_still_stops_its_snapshot(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The request is cancelled while its first stop is held, and the launcher
    is closed next, as a shutdown does. Every run of the snapshot is ended
    before ``close`` returns, the waiting messages included, so none of them
    starts now and none is left queued to start after the restart."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"a1", "b1"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        conversations = ConversationStore(settings.database_path)
        x = conversations.create_conversation("x")
        y = conversations.create_conversation("y")
        a1 = _accept(launcher, x.id, "a1")
        a2 = _accept(launcher, x.id, "a2")
        b1 = _accept(launcher, y.id, "b1")
        b2 = _accept(launcher, y.id, "b2")
        gate = TryEndGate(monkeypatch, a1, 0)
        closing: asyncio.Task[None] | None = None
        try:
            await asyncio.wait_for(provider.started("a1").wait(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(provider.started("b1").wait(), HANG_GUARD_SECONDS)
            request = asyncio.create_task(launcher.stop_all())
            await gate.wait_entered()
            _ = request.cancel()
            [outcome] = await asyncio.gather(request, return_exceptions=True)
            assert isinstance(outcome, asyncio.CancelledError)
            closing = asyncio.create_task(launcher.close())
            # close() has begun before the held stop goes on.
            await entered()
            gate.release.set()
            await asyncio.wait_for(closing, HANG_GUARD_SECONDS)
            assert sorted(provider.prompts) == ["a1", "b1"]
            for run_id in (a1, a2, b1, b2):
                assert run_events(settings, run_id) == [("error", "interrupted")]
        finally:
            gate.release.set()
            provider.release_all()
            if closing is None:
                await launcher.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("caller_waits", [True, False], ids=["caller-waiting", "caller-gone"])
def test_a_stop_all_that_fails_unexpectedly_is_logged_once(
    tmp_path: Path, monkeypatch: MonkeyPatch, caplog: LogCaptureFixture, caller_waits: bool
) -> None:
    """A failure that is not a failed stop reaches the log once, whether the
    caller is still there to get it or has been cancelled, and asyncio is
    never left with an exception nobody retrieved."""

    def broken(store: RunStore) -> list[Run]:
        raise RuntimeError("the snapshot could not be read")

    async def scenario() -> int:
        settings = stop_settings(tmp_path)
        launcher = stop_launcher(
            settings, HeldProvider(set(), False, False), stop_limits(60, 60), None
        )
        log = _StopAllFailureLog()
        run_launch.logger.addHandler(log)
        monkeypatch.setattr(RunStore, "list_in_flight", broken)
        try:
            request = asyncio.create_task(launcher.stop_all())
            if caller_waits:
                with pytest.raises(RuntimeError, match="snapshot could not be read"):
                    await request
            else:
                # The request is waiting on its own loop when it is cancelled.
                await entered()
                _ = request.cancel()
                [outcome] = await asyncio.gather(request, return_exceptions=True)
                assert isinstance(outcome, asyncio.CancelledError)
            _ = await asyncio.wait_for(log.seen.wait(), HANG_GUARD_SECONDS)
            await launcher.close()
        finally:
            run_launch.logger.removeHandler(log)
        return log.count

    with caplog.at_level(logging.ERROR):
        count = asyncio.run(scenario())
        _ = gc.collect()
    assert count == 1
    assert not [record for record in caplog.records if "never retrieved" in record.getMessage()]
