"""Review provider pass (2c): scripted provider, real writer/files/history."""

import asyncio
import json
import logging
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.memory import MemoryFiles, review_pass
from maxd.memory.entries import Applied, Op
from maxd.memory.review import REVIEW_SYSTEM_PROMPT
from maxd.memory.review_pass import MAX_REVIEW_REPLY_CHARS, ReviewPassError, run_review_pass
from maxd.memory.writer import MemoryWriter
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    McpConnection,
    ProviderEvent,
    TextDelta,
    ToolCall,
    Usage,
)
from maxd.store.memory_history import MemoryHistoryStore

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
MEMORY = """# Memory

## Preferences
- Prices in euros, always. _said · 2026-12-01 · prices-euros_

## People
- Ayşe: sister in İzmir. _said · 2026-11-30 · person-ayse_
- Ayşe lives in İzmir. _work · 2026-12-10 · person-ayse-2_
"""
OPS = {
    "ops": [
        {"kind": "update", "key": "prices-euros", "text": "Prices in euros."},
        {
            "kind": "merge",
            "keys": ["person-ayse", "person-ayse-2"],
            "key": "person-ayse-merged",
            "section": "People",
            "text": "Ayşe: sister, lives in İzmir.",
        },
    ]
}


class _Provider:
    """Scripted provider: replays events, records how it was called."""

    def __init__(self, events: list[ProviderEvent]) -> None:
        self._events = events
        self.calls: list[tuple[list[ChatMessage], str, McpConnection | None, ModelChoice]] = []
        self.closed = False

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        self.calls.append((messages, system_prompt, mcp, choice))
        try:
            for event in self._events:
                yield event
        finally:
            self.closed = True


def _setup(tmp_path: Path, memory: str = MEMORY) -> tuple[MemoryFiles, MemoryWriter]:
    templates = tmp_path / "defaults"
    templates.mkdir(exist_ok=True)
    (templates / "IDENTITY.md").write_text("identity\n", encoding="utf-8")
    (templates / "SOUL.md").write_text("soul\n", encoding="utf-8")
    (templates / "MEMORY.md").write_text(memory, encoding="utf-8")
    files = MemoryFiles(tmp_path / "data", templates)
    files.ensure_seeded()
    writer = MemoryWriter(
        files,
        MemoryHistoryStore(tmp_path / "data" / "maxd.sqlite3"),
        tmp_path / "backups",
        now=lambda: NOW,
        crash=lambda point: None,
    )
    return files, writer


def _reply_provider(reply: object) -> _Provider:
    text = reply if isinstance(reply, str) else json.dumps(reply)
    half = len(text) // 2
    return _Provider([TextDelta(text[:half]), Usage(10, 5), TextDelta(text[half:]), Done()])


def _history(tmp_path: Path) -> list[tuple[str, str, str]]:
    with sqlite3.connect(tmp_path / "data" / "maxd.sqlite3") as connection:
        found = connection.execute("SELECT 1 FROM sqlite_master WHERE name='memory_changes'")
        if found.fetchone() is None:  # tables are created on first write
            return []
        query = "SELECT actor, op, state FROM memory_changes ORDER BY id"
        return connection.execute(query).fetchall()


def test_pass_lands_ops_tool_free_and_logs_no_memory_text(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    files, writer = _setup(tmp_path)
    provider = _reply_provider(OPS)
    choice = ModelChoice(model="sonnet", effort="low")
    with caplog.at_level(logging.DEBUG):
        outcome = asyncio.run(run_review_pass(provider, writer, MEMORY, choice=choice))
    assert (outcome.landed, outcome.parse_dropped, outcome.dropped_reasons) == (2, 0, ())
    assert outcome.over_budget is False and outcome.size_bytes == len(files.read().memory.encode())
    text = files.read().memory
    assert "Prices in euros. _said · 2026-12-01 · prices-euros_" in text
    assert "person-ayse-merged" in text and "person-ayse-2" not in text
    assert _history(tmp_path) == [
        ("review", "update", "committed"),
        ("review", "merge", "committed"),
    ]
    assert list((tmp_path / "backups").rglob("*"))
    [(messages, system, mcp, seen_choice)] = provider.calls
    assert mcp is None and system == REVIEW_SYSTEM_PROMPT and seen_choice == choice
    assert [message.role for message in messages] == ["user"]
    assert "_prices-euros_" in messages[0].text
    logged = repr([(record.message, record.__dict__) for record in caplog.records])
    assert "Helsinki" not in logged and "Ayşe" not in logged and "euros" not in logged


def test_still_over_budget_logs_sizes_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _, writer = _setup(tmp_path)
    with caplog.at_level(logging.WARNING):
        outcome = asyncio.run(
            run_review_pass(_reply_provider({"ops": []}), writer, MEMORY, budget_bytes=10)
        )
    assert outcome.landed == 0 and outcome.over_budget is True
    [record] = [r for r in caplog.records if r.message == "memory_over_budget"]
    assert record.size_bytes == outcome.size_bytes and record.budget_bytes == 10  # type: ignore[attr-defined]
    assert "Ayşe" not in repr(record.__dict__)


@pytest.mark.parametrize(
    ("events", "code"),
    [
        ([TextDelta('{"ops": []}'), ToolCall("1", "memory_write"), Done()], "tool_call"),
        ([Error("transient", "provider said secret words")], "transient"),
        ([TextDelta("x" * (MAX_REVIEW_REPLY_CHARS + 1)), Done()], "reply_too_long"),
        ([TextDelta('{"ops": []}')], "stream_ended"),
    ],
)
def test_unusable_reply_rejects_whole_and_applies_nothing(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    events: list[ProviderEvent],
    code: str,
) -> None:
    files, writer = _setup(tmp_path)
    provider = _Provider(events)
    with caplog.at_level(logging.DEBUG), pytest.raises(ReviewPassError) as caught:
        asyncio.run(run_review_pass(provider, writer, MEMORY))
    assert caught.value.code == code and "secret" not in str(caught.value)
    assert files.read().memory == MEMORY and _history(tmp_path) == []
    assert provider.closed
    assert "secret" not in repr([record.__dict__ for record in caplog.records])


def test_malformed_reply_lands_nothing_but_finishes(tmp_path: Path) -> None:
    files, writer = _setup(tmp_path)
    outcome = asyncio.run(run_review_pass(_reply_provider("not json"), writer, MEMORY))
    assert (outcome.landed, outcome.parse_dropped) == (0, 1)
    assert files.read().memory == MEMORY and _history(tmp_path) == []


def test_op_whose_line_moved_during_the_call_drops_stale(tmp_path: Path) -> None:
    moved = MEMORY.replace("Prices in euros, always.", "Prices in euros, usually.")
    files, writer = _setup(tmp_path, moved)
    outcome = asyncio.run(run_review_pass(_reply_provider(OPS), writer, MEMORY))
    assert outcome.landed == 1 and outcome.dropped_reasons == ("stale_base",)
    assert "usually" in files.read().memory


def test_before_land_refusal_lands_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    files, writer = _setup(tmp_path)

    def refuse(applied: Applied, ops: tuple[Op, ...]) -> bool:
        return False

    monkeypatch.setattr(review_pass, "before_land_check", refuse)
    outcome = asyncio.run(run_review_pass(_reply_provider(OPS), writer, MEMORY))
    assert outcome.landed == 0 and outcome.dropped_reasons == ("fact_accounting",)
    assert files.read().memory == MEMORY and _history(tmp_path) == []


def test_cancellation_reaches_the_provider_stream(tmp_path: Path) -> None:
    files, writer = _setup(tmp_path)

    class _Waiting(_Provider):
        async def stream(
            self,
            messages: list[ChatMessage],
            system_prompt: str,
            mcp: McpConnection | None,
            choice: ModelChoice,
        ) -> AsyncIterator[ProviderEvent]:
            try:
                yield TextDelta('{"ops":')
                await asyncio.sleep(60)
                yield Done()
            finally:
                self.closed = True

    provider = _Waiting([])

    async def run() -> None:
        task = asyncio.create_task(run_review_pass(provider, writer, MEMORY))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert provider.closed and files.read().memory == MEMORY
