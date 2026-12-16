"""Reflection wiring (task 544 final slice): tick, dispatch, shadow
record, watermark and failure bookkeeping; scripted provider, fake dispatch."""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from maxd.memory import MemoryFiles
from maxd.memory.reflection_wiring import MemoryReflection, ReflectionWork
from maxd.memory.writer import MemoryWriter
from maxd.providers.base import Done, Provider, ProviderEvent, TextDelta
from maxd.store.db import initialize_database
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.memory_proposed import MemoryProposedStore
from maxd.store.memory_reflection import MemoryReflectionStore

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
MEMORY = "# Memory\n\n## About you\n\n- Lives in Helsinki. _said · 2026-12-01 · home-city_\n"
REPLY = json.dumps({"ops": [{"op": "add", "section": "Preferences", "key": "preference-coffee",
    "text": "Drinks coffee every morning.", "quote": "I drink coffee every morning",
    "why": "A lasting morning habit."}]})  # fmt: skip


class _Provider:
    def __init__(self, reply: str = REPLY) -> None:
        self.reply, self.calls = reply, 0

    async def stream(self, *args: Any) -> AsyncIterator[ProviderEvent]:
        self.calls += 1
        assert args[2] is None  # no MCP connection: tool-free
        yield TextDelta(self.reply)
        yield Done()


class _Rig:
    def __init__(self, tmp_path: Path, *, policy: str = "allow", reply: str = REPLY,
                 answer: str | None = "run-1") -> None:  # fmt: skip
        templates = tmp_path / "defaults"
        templates.mkdir(parents=True)
        for name, text in {"IDENTITY.md": "identity\n", "SOUL.md": "soul\n",
                           "MEMORY.md": MEMORY}.items():  # fmt: skip
            (templates / name).write_text(text, encoding="utf-8")
        self.files = MemoryFiles(tmp_path / "data", templates)
        self.files.ensure_seeded()
        self.db = tmp_path / "data" / "maxd.sqlite3"
        initialize_database(self.db)
        created = (NOW - timedelta(days=2)).isoformat()
        reflected = (NOW - timedelta(days=1)).isoformat()
        with sqlite3.connect(self.db) as connection:
            connection.execute("INSERT INTO conversations (id, title, created_at, kind,"
                " memory_reflected_at) VALUES ('chat-1', 'Chat', ?, 'chat', ?)",
                (created, reflected))  # fmt: skip
            connection.execute("INSERT INTO messages (id, conversation_id, role, text,"
                " created_at) VALUES ('m1', 'chat-1', 'user',"
                " 'I drink coffee every morning.', ?)",
                ((NOW - timedelta(minutes=31)).isoformat(),))  # fmt: skip
        self.provider, self.answer = _Provider(reply), answer
        self.work: list[ReflectionWork] = []
        self.store = MemoryReflectionStore(self.db)
        writer = MemoryWriter(self.files, MemoryHistoryStore(self.db), tmp_path / "backups",
                              now=lambda: NOW, crash=lambda point: None)  # fmt: skip
        self.reflection = MemoryReflection(
            self.files, writer, cast(Provider, self.provider), self.store,
            MemoryProposedStore(self.db),
            MemoryHistoryStore(self.db), policy=lambda: policy, dispatch=self._dispatch,
            refuse=lambda: None, now=lambda: NOW)  # fmt: skip

    def _dispatch(self, work: ReflectionWork) -> str | None:
        self.work.append(work)
        return self.answer

    def rows(self, sql: str) -> list[tuple[object, ...]]:
        with sqlite3.connect(self.db) as connection:
            return connection.execute(sql).fetchall()


def test_shadow_pass_records_proposed_and_advances_watermark(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    rig.reflection.tick()
    assert len(rig.work) == 1 and rig.store.passes_on(NOW.date()) == 1
    asyncio.run(rig.work[0]())
    assert rig.provider.calls == 1
    assert rig.rows("SELECT state, actor, entry_key FROM memory_changes") == [
        ("proposed", "reflection", "preference-coffee")
    ]
    assert rig.rows("SELECT proposed, accepted FROM memory_reflection_captures") == [(1, 1)]
    assert rig.rows("SELECT memory_reflected_message_id FROM conversations") == [("m1",)]
    assert rig.files.snapshot("memory").data.decode() == MEMORY  # shadow never writes


def test_policy_block_and_busy_dispatch_claim_no_pass(tmp_path: Path) -> None:
    blocked = _Rig(tmp_path / "blocked", policy="block")
    blocked.reflection.tick()
    assert blocked.work == [] and blocked.store.passes_on(NOW.date()) == 0
    busy = _Rig(tmp_path / "busy", answer=None)
    busy.reflection.tick()
    assert busy.store.passes_on(NOW.date()) == 0  # claimed, then refunded


def test_failed_pass_counts_a_failure_and_keeps_the_watermark(tmp_path: Path) -> None:
    rig = _Rig(tmp_path, reply="not json")
    rig.reflection.tick()
    with pytest.raises(ValueError):
        asyncio.run(rig.work[0]())
    assert rig.rows("SELECT failures, examined_through_message_id"
                    " FROM memory_reflection_failures") == [(1, "m1")]  # fmt: skip
    assert rig.rows("SELECT memory_reflected_message_id FROM conversations") == [(None,)]
