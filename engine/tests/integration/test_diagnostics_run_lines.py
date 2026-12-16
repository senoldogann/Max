"""A run's provider and end lines, each written by its real call site (task 366).

Every run here goes through the real launcher, a real store and the real sink
file: a private run that finishes, a stream that raises, ends on an ``Error``
event, ends with no terminal event, is rejected as a text job (in the stream,
or at its commit), or is stopped.
Each test waits for the run task itself, so the line is on disk when it reads.
The last two end a run whose row cannot give a duration: it gets no end line,
and the run still ends as it would have.
"""

import asyncio
import json
import logging
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pytest

from maxd.api.run_launch import RunLauncher
from maxd.api.text_job import TextJob, TextJobInvalid
from maxd.diagnostics.current import set_sink, utc_now
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Error,
    McpConnection,
    Provider,
    StreamEvent,
    TextDelta,
    ToolCall,
)
from maxd.store import ConversationStore, RunStore
from support.run_stop import HeldProvider, stop_launcher, stop_limits, stop_settings
from support.waits import HANG_GUARD_SECONDS


class _RaisingProvider:
    """A provider whose stream fails before it yields anything."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        raise ConnectionError("provider went away")
        yield TextDelta("never")


class _AuthErrorProvider:
    """A provider that ends its stream with an ``auth`` error event."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield Error("auth", "signed out")


class _NoEndProvider:
    """A provider whose stream stops without a terminal event."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta("partial")


class _ToolCallingProvider:
    """A provider that calls a tool, which a text job rejects."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield ToolCall("call-1", "browser_open", None)


def _lines(log_dir: Path, run_id: str) -> list[dict[str, object]]:
    path = log_dir / SINK_FILE_NAME
    if not path.exists():
        return []
    read = [json.loads(line) for line in path.read_text().splitlines()]
    return [line for line in read if line.get("run_id") == run_id]


def _job() -> TextJob:
    return TextJob("ideas", "ideas", "Suggest.", "suggest", lambda text: text)


async def _finish(launcher: RunLauncher) -> None:
    """Wait for every run task: its terminal write, and so its line, is done."""
    await asyncio.wait_for(
        asyncio.gather(*launcher.tasks, return_exceptions=True), HANG_GUARD_SECONDS
    )


def _run_with(
    tmp_path: Path, provider: Provider, start: Callable[[RunLauncher, str], str | None]
) -> list[dict[str, object]]:
    """Start one run with ``start``, wait for it to end, and return its lines."""
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        settings = stop_settings(tmp_path)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)

        async def scenario() -> str:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = start(launcher, chat.id)
            assert run_id is not None
            await _finish(launcher)
            return run_id

        try:
            run_id = asyncio.run(scenario())
        finally:
            asyncio.run(launcher.close())
    finally:
        set_sink(None)
    return _lines(log_dir, run_id)


def _chat(launcher: RunLauncher, conversation_id: str) -> str | None:
    return launcher.interactive(conversation_id, "first", None, ())


def _text_job(launcher: RunLauncher, conversation_id: str) -> str | None:
    return launcher.text_job(_job())


def test_a_private_run_that_finishes_writes_one_finished_line(tmp_path: Path) -> None:
    lines = _run_with(tmp_path, HeldProvider(set(), False, False), _text_job)
    [final] = [line for line in lines if line["kind"] == "run_finalized"]
    assert final["status"] == "finished"
    assert final["code"] is None
    [call] = [line for line in lines if line["kind"] == "provider_call"]
    assert call["code"] is None


@pytest.mark.parametrize(
    ("provider", "code"),
    [
        (_RaisingProvider(), "transient"),
        (_AuthErrorProvider(), "auth"),
        (_NoEndProvider(), "transient"),
    ],
    ids=["raise", "error-event", "no-terminal-event"],
)
def test_a_failed_stream_writes_one_provider_line_with_its_code(
    tmp_path: Path, provider: Provider, code: str
) -> None:
    lines = _run_with(tmp_path, provider, _chat)
    [call] = [line for line in lines if line["kind"] == "provider_call"]
    assert call["code"] == code
    [final] = [line for line in lines if line["kind"] == "run_finalized"]
    assert final["code"] == code


def test_a_rejected_text_job_writes_malformed_on_both_lines(tmp_path: Path) -> None:
    lines = _run_with(tmp_path, _ToolCallingProvider(), _text_job)
    [call] = [line for line in lines if line["kind"] == "provider_call"]
    [final] = [line for line in lines if line["kind"] == "run_finalized"]
    assert (call["code"], final["code"]) == ("malformed", "malformed")


def _reject(text: str) -> str:
    raise TextJobInvalid("The reply was not what the job asked for.")


def _rejected_at_commit(launcher: RunLauncher, conversation_id: str) -> str | None:
    return launcher.text_job(TextJob("ideas", "ideas", "Suggest.", "suggest", _reject))


def test_a_reply_rejected_at_its_commit_leaves_the_provider_line_without_a_code(
    tmp_path: Path,
) -> None:
    """The provider answered, so its line is clean; the job's own check
    rejected the answer in the commit step, so the end line has the reason."""
    lines = _run_with(tmp_path, HeldProvider(set(), False, False), _rejected_at_commit)
    [call] = [line for line in lines if line["kind"] == "provider_call"]
    [final] = [line for line in lines if line["kind"] == "run_finalized"]
    assert (call["code"], final["status"], final["code"]) == (None, "failed", "malformed")


def test_a_stopped_stream_writes_an_interrupted_provider_line(tmp_path: Path) -> None:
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
            assert await launcher.stop(run_id, reason="owner") == "stopped"
            await _finish(launcher)
            return run_id

        try:
            stopped = asyncio.run(scenario())
        finally:
            provider.release_all()
            asyncio.run(launcher.close())
    finally:
        set_sink(None)
    lines = _lines(log_dir, stopped)
    [call] = [line for line in lines if line["kind"] == "provider_call"]
    assert call["code"] == "interrupted"
    [final] = [line for line in lines if line["kind"] == "run_finalized"]
    assert final["status"] == "cancelled"


_UNREADABLE = pytest.mark.parametrize(
    "created_at", ["not a time", "2026-12-12 10:00:00"], ids=["unparsable", "no-offset"]
)
"""Two row times that give no duration: one that is no time, one with no UTC offset."""

type _Act = Callable[[RunLauncher, HeldProvider, Path, str, str], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class _TwoEnded:
    """A chat's two messages after both runs ended, and the sink they wrote to."""

    sink: DiagnosticsSink
    database_path: Path
    first: str
    second: str


def _damage_created_at(database_path: Path, run_id: str, created_at: str) -> None:
    with closing(sqlite3.connect(database_path)) as connection, connection:
        _ = connection.execute("UPDATE runs SET created_at = ? WHERE id = ?", (created_at, run_id))


def _two_messages(tmp_path: Path, act: _Act) -> _TwoEnded:
    """Hold a chat's first message with a second one waiting behind it, run
    ``act``, and wait until both runs have ended."""
    sink = DiagnosticsSink(tmp_path / "logs", utc_now)
    set_sink(sink)
    try:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)

        async def scenario() -> tuple[str, str]:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            first = launcher.interactive(chat.id, "first", None, ())
            second = launcher.interactive(chat.id, "second", None, ())
            assert first is not None
            assert second is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            await act(launcher, provider, settings.database_path, first, second)
            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await _finish(launcher)
            return first, second

        try:
            first, second = asyncio.run(scenario())
        finally:
            provider.release_all()
            asyncio.run(launcher.close())
    finally:
        set_sink(None)
    return _TwoEnded(sink, settings.database_path, first, second)


def _status(ended: _TwoEnded, run_id: str) -> str:
    run = RunStore(ended.database_path).get_run(run_id)
    assert run is not None
    return run.status


def _assert_only_the_line_is_missing(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    ended: _TwoEnded,
    unreadable: str,
    created_at: str,
) -> None:
    """The unreadable run has no end line, and that is logged and counted once;
    the other run has its line and nothing else failed."""
    log_dir = tmp_path / "logs"
    assert "run_finalized" not in [line["kind"] for line in _lines(log_dir, unreadable)]
    readable = ended.second if unreadable == ended.first else ended.first
    [_] = [line for line in _lines(log_dir, readable) if line["kind"] == "run_finalized"]
    assert ended.sink.failures == 1
    errors = [record for record in caplog.records if record.levelno >= logging.ERROR]
    [unbuilt] = errors
    assert unbuilt.getMessage() == "run_end_line_unbuilt"
    assert (getattr(unbuilt, "run_id", None), getattr(unbuilt, "created_at", None)) == (
        unreadable,
        created_at,
    )


@_UNREADABLE
def test_a_stop_of_a_run_with_an_unreadable_row_time_starts_the_next_message(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, created_at: str
) -> None:
    async def stop_the_first(
        launcher: RunLauncher, provider: HeldProvider, database_path: Path, first: str, second: str
    ) -> None:
        _damage_created_at(database_path, first, created_at)
        assert await launcher.stop(first, reason="owner") == "stopped"

    with caplog.at_level(logging.ERROR):
        ended = _two_messages(tmp_path, stop_the_first)
    assert (_status(ended, ended.first), _status(ended, ended.second)) == ("error", "done")
    _assert_only_the_line_is_missing(tmp_path, caplog, ended, ended.first, created_at)


@_UNREADABLE
def test_a_reply_to_a_message_with_an_unreadable_row_time_still_finishes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, created_at: str
) -> None:
    """The waiting message's row is read when its run starts, so the natural
    finish is the path that meets the unreadable time."""

    async def release_the_first(
        launcher: RunLauncher, provider: HeldProvider, database_path: Path, first: str, second: str
    ) -> None:
        _damage_created_at(database_path, second, created_at)
        provider.release("first")

    with caplog.at_level(logging.ERROR):
        ended = _two_messages(tmp_path, release_the_first)
    assert (_status(ended, ended.first), _status(ended, ended.second)) == ("done", "done")
    _assert_only_the_line_is_missing(tmp_path, caplog, ended, ended.second, created_at)
