"""Every end state of a run leaves exactly one ``run_finalized`` line (task 366).

The review's blocker: a stopped, timed-out, crashed or recovered run never got
the line, because it was written only on ``execute_run``'s natural path. It is
written now where the terminal event is committed, so all four are covered.
"""

import asyncio
import json
import logging
from pathlib import Path

from maxd.api.run_execute import interrupt_crashed_run
from maxd.diagnostics.current import set_sink, utc_now
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from maxd.recovery import recover_interrupted_runs
from maxd.store import ConversationStore, RunStore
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
            run_id = launcher.interactive(chat.id, "first", None)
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
            run_id = launcher.interactive(chat.id, "first", None)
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


def test_a_crashed_run_writes_one_cancelled_line(tmp_path: Path) -> None:
    settings = stop_settings(tmp_path)
    runs = RunStore(settings.database_path)
    chat = ConversationStore(settings.database_path).create_conversation("chat")
    crashing = runs.create_run(chat.id)
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        interrupt_crashed_run(settings.database_path, crashing.id)
    finally:
        set_sink(None)
    [line] = [item for item in _lines(log_dir) if item["kind"] == "run_finalized"]
    assert line["run_id"] == crashing.id
    assert line["status"] == "cancelled"
    assert line["code"] == "interrupted"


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
