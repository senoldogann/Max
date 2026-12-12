"""A run's provider and end lines, each written by its real call site (task 366).

Every run here goes through the real launcher, a real store and the real sink
file: a private run that finishes, a stream that raises, ends on an ``Error``
event, ends with no terminal event, is rejected as a text job, or is stopped.
Each test waits for the run task itself, so the line is on disk when it reads.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest

from maxd.api.run_launch import RunLauncher
from maxd.api.text_job import TextJob
from maxd.diagnostics.current import set_sink, utc_now
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from maxd.providers.base import (
    ChatMessage,
    Error,
    McpConnection,
    Provider,
    StreamEvent,
    TextDelta,
    ToolCall,
)
from maxd.store import ConversationStore
from support.run_stop import HeldProvider, stop_launcher, stop_limits, stop_settings
from support.waits import HANG_GUARD_SECONDS


class _RaisingProvider:
    """A provider whose stream fails before it yields anything."""

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        raise ConnectionError("provider went away")
        yield TextDelta("never")


class _AuthErrorProvider:
    """A provider that ends its stream with an ``auth`` error event."""

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        yield Error("auth", "signed out")


class _NoEndProvider:
    """A provider whose stream stops without a terminal event."""

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta("partial")


class _ToolCallingProvider:
    """A provider that calls a tool, which a text job rejects."""

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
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
    return launcher.interactive(conversation_id, "first", None)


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


def test_a_stopped_stream_writes_an_interrupted_provider_line(tmp_path: Path) -> None:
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
