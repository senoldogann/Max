"""Every end state of a run leaves exactly one ``run_finalized`` line (task 366).

The review's blocker: a stopped, timed-out, crashed or recovered run never got
the line, because it was written only on ``execute_run``'s natural path. It is
written now where the terminal event is committed, so all four are covered.
"""

import asyncio
import json
import logging
import sqlite3
from pathlib import Path

import pytest

from maxd.api import run_launch
from maxd.api.run_crash import FinalWriteFailed, crashed_run_event, end_crashed_run
from maxd.approvals.broker import ApprovalBroker
from maxd.diagnostics.current import set_sink, utc_now
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from maxd.json_types import JsonObject
from maxd.providers.base import Done, Error
from maxd.recovery import recover_interrupted_runs
from maxd.run_error_detail import CRASHED_MESSAGE, INTERRUPTED_MESSAGE, NOT_SAVED_MESSAGE
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from support.run_stop import HeldProvider, stop_launcher, stop_limits, stop_settings
from support.waits import HANG_GUARD_SECONDS

logger = logging.getLogger(__name__)


def _lines(log_dir: Path) -> list[dict[str, object]]:
    path = log_dir / SINK_FILE_NAME
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_a_stopped_run_writes_one_cancelled_line(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)

        async def scenario() -> str:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            assert await launcher.stop(run_id) == "stopped"
            return run_id

        try:
            stopped = asyncio.run(scenario())
        finally:
            provider.release_all()
            asyncio.run(launcher.close())
    finally:
        set_sink(None)
    [line] = [item for item in _lines(log_dir) if item["kind"] == "run_finalized"]
    assert line["run_id"] == stopped
    assert line["status"] == "cancelled"
    assert line["code"] == "interrupted"


def test_a_timed_out_run_writes_one_timed_out_line(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(0.2, 60), None)

        async def scenario() -> str:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            stored = RunStore(settings.database_path)
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while (run := stored.get_run(run_id)) is None or run.status != "error":
                    await asyncio.sleep(0.02)
            return run_id

        try:
            timed_out = asyncio.run(scenario())
        finally:
            provider.release_all()
            asyncio.run(launcher.close())
    finally:
        set_sink(None)
    [line] = [item for item in _lines(log_dir) if item["kind"] == "run_finalized"]
    assert line["run_id"] == timed_out
    assert line["status"] == "timed_out"
    assert line["code"] == "timed_out"


def test_a_crashed_run_writes_one_failed_line(tmp_path: Path) -> None:
    settings = stop_settings(tmp_path)
    runs = RunStore(settings.database_path)
    chat = ConversationStore(settings.database_path).create_conversation("chat")
    crashing = runs.create_run(chat.id)
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        end_crashed_run(settings.database_path, crashing.id, Error("transient", CRASHED_MESSAGE))
    finally:
        set_sink(None)
    [line] = [item for item in _lines(log_dir) if item["kind"] == "run_finalized"]
    assert line["run_id"] == crashing.id
    assert line["status"] == "failed"
    assert line["code"] == "transient"


def test_the_crash_event_says_what_ended_the_run() -> None:
    # A stop, watchdog or shutdown already ending the run keeps the
    # interrupted backup; a failed final write is never a cancellation,
    # and neither is any other crash nobody asked for.
    assert crashed_run_event(RuntimeError("boom"), True) == Error(
        "interrupted", INTERRUPTED_MESSAGE
    )
    assert crashed_run_event(FinalWriteFailed("x"), True) == Error("transient", NOT_SAVED_MESSAGE)
    assert crashed_run_event(RuntimeError("boom"), False) == Error("transient", CRASHED_MESSAGE)


def _terminal(settings: Settings, run_id: str) -> list[JsonObject]:
    events = RunStore(settings.database_path).list_events(run_id, 0)
    return [event.data for event in events if event.type in ("done", "error")]


async def _until_terminal(settings: Settings, run_id: str) -> None:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while (run := store.get_run(run_id)) is None or run.status not in ("done", "error"):
            await asyncio.sleep(0.02)


def test_a_final_write_failure_ends_failed_not_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nobody stopped the run, so its end must not read as a cancellation.

    The shielded commit of the finished reply raises once, as a disk
    error in the final write does; the crash path then ends the row.
    """
    settings = stop_settings(tmp_path)
    finish = run_launch.finish_chat_message
    attempts = 0

    def failing_finish(
        path: Path,
        run: Run,
        event: Error | Done,
        reply: str,
        items_json: str | None,
        items_schema: int | None,
        tool_digest: str | None,
    ) -> bool:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise sqlite3.OperationalError("disk I/O error")
        return finish(path, run, event, reply, items_json, items_schema, tool_digest)

    monkeypatch.setattr(run_launch, "finish_chat_message", failing_finish)
    provider = HeldProvider(set(), False, False)
    launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:

        async def scenario() -> str:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await _until_terminal(settings, run_id)
            return run_id

        try:
            run_id = asyncio.run(scenario())
        finally:
            asyncio.run(launcher.close())
    finally:
        set_sink(None)
    assert attempts == 1
    assert _terminal(settings, run_id) == [
        {"type": "error", "code": "transient", "message": NOT_SAVED_MESSAGE}
    ]
    [line] = [item for item in _lines(log_dir) if item["kind"] == "run_finalized"]
    assert line["run_id"] == run_id
    assert line["status"] == "failed"
    assert line["code"] == "transient"


def test_a_task_crash_outside_the_final_write_ends_failed_not_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crash that is not the final write still is nobody's cancellation."""
    settings = stop_settings(tmp_path)

    def broken_end_run(_broker: ApprovalBroker, _run_id: str) -> None:
        raise RuntimeError("broker cleanup failed")

    monkeypatch.setattr(ApprovalBroker, "end_run", broken_end_run)
    provider = HeldProvider(set(), False, False)
    launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:

        async def scenario() -> str:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await _until_terminal(settings, run_id)
            return run_id

        try:
            run_id = asyncio.run(scenario())
        finally:
            asyncio.run(launcher.close())
    finally:
        set_sink(None)
    assert _terminal(settings, run_id) == [
        {"type": "error", "code": "transient", "message": CRASHED_MESSAGE}
    ]
    [line] = [item for item in _lines(log_dir) if item["kind"] == "run_finalized"]
    assert line["run_id"] == run_id
    assert line["status"] == "failed"
    assert line["code"] == "transient"


def test_restart_recovery_writes_one_cancelled_line(tmp_path: Path) -> None:
    settings = stop_settings(tmp_path)
    runs = RunStore(settings.database_path)
    chat = ConversationStore(settings.database_path).create_conversation("chat")
    interrupted = runs.create_run(chat.id)
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        assert recover_interrupted_runs(runs, logger) == 1
    finally:
        set_sink(None)
    [line] = [item for item in _lines(log_dir) if item["kind"] == "run_finalized"]
    assert line["run_id"] == interrupted.id
    assert line["status"] == "cancelled"
    measured = line["duration_ms"]
    assert isinstance(measured, float) and measured >= 0.0


def _crash_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_end_run(_broker: ApprovalBroker, _run_id: str) -> None:
        raise RuntimeError("broker cleanup failed")

    monkeypatch.setattr(ApprovalBroker, "end_run", broken_end_run)


def test_a_stop_that_meets_a_crashing_cleanup_ends_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The task raises while the owner's stop is ending it: the
    launcher sees the stop in flight and the run ends
    ``interrupted``, with one ``cancelled`` line."""
    caplog.set_level(logging.INFO)
    _crash_cleanup(monkeypatch)
    settings = stop_settings(tmp_path)
    provider = HeldProvider({"first"}, False, False)
    launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:

        async def scenario() -> str:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            _ = await launcher.stop(run_id)
            return run_id

        try:
            run_id = asyncio.run(scenario())
        finally:
            provider.release_all()
            asyncio.run(launcher.close())
    finally:
        set_sink(None)
    assert [r.getMessage() for r in caplog.records].count("run_task_failed") == 1
    assert _terminal(settings, run_id) == [
        {"type": "error", "code": "interrupted", "message": INTERRUPTED_MESSAGE}
    ]
    [line] = [item for item in _lines(log_dir) if item["kind"] == "run_finalized"]
    assert line["status"] == "cancelled"


def test_a_shutdown_that_meets_a_crashing_cleanup_ends_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The same through a shutdown: the launcher remembers that it
    cancelled the task itself."""
    caplog.set_level(logging.INFO)
    _crash_cleanup(monkeypatch)
    settings = stop_settings(tmp_path)
    provider = HeldProvider({"first"}, False, False)
    launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:

        async def scenario() -> str:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            await launcher.close()
            return run_id

        run_id = asyncio.run(scenario())
    finally:
        set_sink(None)
    assert [r.getMessage() for r in caplog.records].count("run_task_failed") == 1
    assert _terminal(settings, run_id) == [
        {"type": "error", "code": "interrupted", "message": INTERRUPTED_MESSAGE}
    ]
    [line] = [item for item in _lines(log_dir) if item["kind"] == "run_finalized"]
    assert line["status"] == "cancelled"
