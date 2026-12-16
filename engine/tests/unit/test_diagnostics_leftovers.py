"""Diagnostics sink review leftovers (tasks 478 and 479, PR #332 reviews).

Each test names the review finding it pins: a cancelled gate check that
rewrote the owner's answer, a sink write that could spin or tear a line,
a terminal line lost when the notify after it raised, and a run-end line
built from a row time nobody could read.
"""

import asyncio
import json
import logging
import os
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.types import Approval
from maxd.diagnostics.current import set_sink, utc_now, write_run_end
from maxd.diagnostics.lines import RunAdmitted
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from maxd.providers.base import Done, Error
from maxd.store import ConversationStore, RunStore
from maxd.store.chat_queue import finish_chat_message
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_TARGET = ToolTarget("https://example.test/", "open")
_REQUEST_ID = "4e1c1d1c-0000-4000-8000-000000000009"


async def _pending_card(fixture: PolicyFixture) -> str:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [card] = pending
    return card.id


def _lines(log_dir: Path, kind: str) -> list[dict[str, object]]:
    path = log_dir / SINK_FILE_NAME
    if not path.exists():
        return []
    read = [json.loads(line) for line in path.read_text().splitlines()]
    return [line for line in read if line["kind"] == kind]


def test_a_check_cancelled_after_the_owner_answered_writes_that_answer(tmp_path: Path) -> None:
    """The owner allowed, then the check was cancelled before it resumed:
    the line says ``allowed``, as the store does, not ``expired`` (task 478)."""
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("web_browsing", "ask")
        run = fixture.run("full_auto")

        async def scenario() -> None:
            task = asyncio.create_task(fixture.gate.check(run, "browser_open", _TARGET))
            card = await _pending_card(fixture)
            assert fixture.broker.decide(card, True, fixture.device_id, None) is not None
            # No await between the answer and the cancel: the check has not
            # resumed, so the cancellation lands on a waiter that holds a result.
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        asyncio.run(scenario())
        stored = fixture.store.list(["allowed"], 10)
        assert len(stored) == 1
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "gate_decision")
    assert line["decision"] == "asked"
    assert line["resolution"] == "allowed"
    assert line["reason"] == "ended"


def test_a_check_cancelled_through_end_run_writes_expired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run end cancels a listening check (task 478). The merge-queue flake
    (task 891): a visible row alone does not mean the broker is listening yet.
    """
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        # Only end_run should expire this card, not an unrelated timer under load.
        fixture = PolicyFixture(tmp_path, float("inf"))
        fixture.set_policy("web_browsing", "ask")
        run = fixture.run("full_auto")

        async def scenario() -> None:
            opened = asyncio.Future[Approval]()

            class Notifier:
                async def approval_needed(self, card: Approval) -> None:
                    # No yield: the broker reaches its waiter before this test resumes.
                    opened.set_result(card)

            monkeypatch.setattr(fixture.broker, "notify", Notifier())
            task = asyncio.create_task(fixture.gate.check(run, "browser_open", _TARGET))
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                card = await opened
                [pending] = fixture.store.list(["pending"], 10)
                assert pending.id == card.id and pending.run_id == run.run_id
                await fixture.broker.end_run(run.run_id)
                await asyncio.wait({task})
            with pytest.raises(asyncio.CancelledError):
                await task
            assert fixture.store.status_of(card.id) == "expired"

        asyncio.run(scenario())
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "gate_decision")
    assert line["run_id"] == run.run_id
    assert line["decision"] == "asked"
    assert line["resolution"] == "expired"
    assert line["reason"] == "ended"


def test_a_decision_request_id_is_kept_only_for_a_decision(tmp_path: Path) -> None:
    """A request id rides only a decision the broker actually made: a
    decide that returns ``None`` records nothing for the gate line, and
    ``end_run`` clears what a decision recorded (task 478)."""
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("web_browsing", "ask")
        run = fixture.run("full_auto")

        async def scenario() -> None:
            task = asyncio.create_task(fixture.gate.check(run, "browser_open", _TARGET))
            card = await _pending_card(fixture)
            # No such card: this decide makes no decision, so its request
            # id must not reach the line of the decision that follows.
            assert (
                fixture.broker.decide("no-such-card", True, fixture.device_id, None, _REQUEST_ID)
                is None
            )
            assert fixture.broker.decide(card, True, fixture.device_id, None) is not None
            assert (await task).allowed

        asyncio.run(scenario())
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "gate_decision")
    assert line["resolution"] == "allowed"
    assert line["request_id"] is None


def test_a_decisions_request_id_reaches_the_gate_line(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("web_browsing", "ask")
        run = fixture.run("full_auto")

        async def scenario() -> None:
            task = asyncio.create_task(fixture.gate.check(run, "browser_open", _TARGET))
            card = await _pending_card(fixture)
            decided = fixture.broker.decide(card, False, fixture.device_id, None, _REQUEST_ID)
            assert decided is not None
            assert not (await task).allowed

        asyncio.run(scenario())
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "gate_decision")
    assert line["request_id"] == _REQUEST_ID


def test_a_zero_byte_sink_write_fails_instead_of_spinning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``os.write`` returning 0 looped forever under the sink lock (task 478)."""
    sink = DiagnosticsSink(tmp_path, utc_now)

    def zero_write(_fd: int, _data: bytes) -> int:
        return 0

    monkeypatch.setattr(os, "write", zero_write)
    sink.write(RunAdmitted("a", "b", "created"))
    assert sink.failures == 1
    assert sink.failed_writes == 1
    assert sink.unbuilt_lines == 0


def test_a_sink_write_that_raises_mid_line_leaves_no_torn_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A partial write then a raise truncated back to the size before the
    write, so the next line is not glued onto a torn one (task 478)."""
    sink = DiagnosticsSink(tmp_path, utc_now)
    sink.write(RunAdmitted("first", "run-1", "created"))
    before = (tmp_path / SINK_FILE_NAME).read_bytes()
    real_write = os.write
    calls = 0

    def partial_then_raise(fd: int, data: bytes) -> int:
        nonlocal calls
        calls += 1
        if calls == 1:
            return real_write(fd, data[: len(data) // 2])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "write", partial_then_raise)
    sink.write(RunAdmitted("second", "run-1", "created"))
    assert sink.failures == 1
    assert (tmp_path / SINK_FILE_NAME).read_bytes() == before
    monkeypatch.setattr(os, "write", real_write)
    sink.write(RunAdmitted("third", "run-1", "created"))
    assert [line["request_id"] for line in _lines(tmp_path, "run_admitted")] == ["first", "third"]


def _store_with_run(tmp_path: Path) -> tuple[RunStore, str, str]:
    runs = RunStore(tmp_path / "max.db")
    chat = ConversationStore(tmp_path / "max.db").create_conversation("chat")
    run = runs.create_run(chat.id)
    return runs, chat.id, run.id


def _raising_notify(_path: Path, _run_id: str) -> None:
    raise RuntimeError("notify failed")


def test_try_end_run_writes_its_line_before_the_notify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The line is written before the notify at every terminal write, so a
    notify that raises after the commit still leaves the line (task 478)."""
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        runs, _chat_id, run_id = _store_with_run(tmp_path)
        monkeypatch.setattr("maxd.store.runs.notify_run_changed", _raising_notify)
        with pytest.raises(RuntimeError, match="notify failed"):
            runs.try_end_run(run_id, Error("interrupted", "Stopped."))
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "run_finalized")
    assert (line["run_id"], line["status"]) == (run_id, "cancelled")


def test_finish_existing_run_writes_its_line_before_the_notify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        runs, _chat_id, run_id = _store_with_run(tmp_path)
        run = runs.get_run(run_id)
        assert run is not None
        monkeypatch.setattr("maxd.store.runs.notify_run_changed", _raising_notify)
        with pytest.raises(RuntimeError, match="notify failed"):
            runs.finish_existing_run(run, Done(), "reply")
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "run_finalized")
    assert (line["run_id"], line["status"]) == (run_id, "finished")


def test_finish_chat_message_writes_its_line_before_the_notify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        runs, _chat_id, run_id = _store_with_run(tmp_path)
        run = runs.get_run(run_id)
        assert run is not None
        monkeypatch.setattr("maxd.store.chat_queue.notify_run_changed", _raising_notify)
        with pytest.raises(RuntimeError, match="notify failed"):
            finish_chat_message(tmp_path / "max.db", run, Done(), "reply")
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "run_finalized")
    assert (line["run_id"], line["status"]) == (run_id, "finished")


def test_a_blob_created_at_ends_the_run_with_no_line_and_a_count(tmp_path: Path) -> None:
    """``created_at`` stored as a BLOB raised ``TypeError`` out of the store
    after the commit; it is an unbuilt line now, counted (task 479)."""
    log_dir = tmp_path / "logs"
    sink = DiagnosticsSink(log_dir, utc_now)
    set_sink(sink)
    try:
        runs, _chat_id, run_id = _store_with_run(tmp_path)
        with closing(sqlite3.connect(tmp_path / "max.db")) as connection, connection:
            connection.execute(
                "UPDATE runs SET created_at = ? WHERE id = ?", (sqlite3.Binary(b"\x00\x01"), run_id)
            )
        assert runs.try_end_run(run_id, Error("interrupted", "Stopped."))
    finally:
        set_sink(None)
    assert _lines(log_dir, "run_finalized") == []
    assert sink.unbuilt_lines == 1
    assert sink.failed_writes == 0
    assert sink.failures == 1


def test_finish_existing_run_with_an_unreadable_created_at(tmp_path: Path) -> None:
    """The direct store call: no line, counted once, returns ``True`` (task 479)."""
    log_dir = tmp_path / "logs"
    sink = DiagnosticsSink(log_dir, utc_now)
    set_sink(sink)
    try:
        runs, _chat_id, run_id = _store_with_run(tmp_path)
        run = runs.get_run(run_id)
        assert run is not None
        damaged = replace(run, created_at=cast(str, b"not a time"))
        assert runs.finish_existing_run(damaged, Done(), "reply")
    finally:
        set_sink(None)
    assert _lines(log_dir, "run_finalized") == []
    assert sink.unbuilt_lines == 1
    assert sink.failures == 1


def test_a_created_at_after_the_end_writes_no_negative_duration(tmp_path: Path) -> None:
    """A clock step backwards makes the pair unbuildable: logged and
    counted, no line, never a negative ``duration_ms`` (task 479)."""
    log_dir = tmp_path / "logs"
    sink = DiagnosticsSink(log_dir, utc_now)
    set_sink(sink)
    try:
        runs, _chat_id, run_id = _store_with_run(tmp_path)
        run = runs.get_run(run_id)
        assert run is not None
        future = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        assert runs.finish_existing_run(replace(run, created_at=future), Done(), "reply")
    finally:
        set_sink(None)
    assert _lines(log_dir, "run_finalized") == []
    assert sink.unbuilt_lines == 1


def test_the_unbuilt_record_carries_its_traceback(caplog: pytest.LogCaptureFixture) -> None:
    """``run_end_line_unbuilt`` keeps ``exc_info`` so the reader sees why
    the line could not be built (task 479)."""
    with caplog.at_level(logging.ERROR):
        write_run_end("run-1", Done(), "not a time", datetime.now(UTC).isoformat())
    [record] = [r for r in caplog.records if r.getMessage() == "run_end_line_unbuilt"]
    assert record.exc_info is not None
    assert record.exc_info[0] is ValueError


def test_failed_writes_and_unbuilt_lines_count_apart(tmp_path: Path) -> None:
    """The manifest reader can tell a write that failed from a line that
    was never built; ``failures`` stays their sum (task 479)."""
    blocked = tmp_path / "not-a-folder"
    blocked.write_text("")
    sink = DiagnosticsSink(blocked, utc_now)
    sink.write(RunAdmitted("a", "b", "created"))
    sink.count_unwritten()
    assert (sink.failed_writes, sink.unbuilt_lines, sink.failures) == (1, 1, 2)
