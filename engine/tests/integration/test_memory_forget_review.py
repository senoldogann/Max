"""Task 543 review (t3 message 4530): forget must actually forget.

One regression test per review item 1-10: the digest naming the forgotten
text, an old quote lifting a tombstone, text-hash spellings, a second
forget overwriting the first tombstone, update/move/forget after a
lifted re-add, the WAL keeping blanked text, backups never rotating
out, the Ask card keeping the removed line, tidy losing a deferred
forget, and the dry run skipping the forgotten-text check.
"""

import asyncio
import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.approvals.presentation import approval_presentation, presentation_json
from maxd.approvals.summary import target_details
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.consolidation import COOLDOWN, MemoryConsolidation, back_up
from maxd.memory.entries import Op, line_hash
from maxd.memory.writer import MemoryWriter
from maxd.store.db import initialize_database
from maxd.store.memory_history import MemoryHistoryStore, text_hash
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate

RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
MEMORY = "# Memory\n\n## About you\n\n- Lives in Helsinki. _said · 2026-12-01 · home-city_\n"
BASE = datetime.now(UTC)


class _Gate:
    """An allowing gate that records every target it was shown (a card)."""

    def __init__(self) -> None:
        self.targets: list[ToolTarget] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.targets.append(target)
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _setup(
    tmp_path: Path, memory: str = MEMORY, gate: _Gate | None = None
) -> tuple[MemoryFiles, ToolRegistry]:
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    _ = (tmp_path / "MEMORY.md").write_text(memory, encoding="utf-8")
    initialize_database(tmp_path / "maxd.sqlite3")
    tools = MemoryTools(
        files, gate or FullAutoGate(), tmp_path / "backups", tmp_path / "maxd.sqlite3"
    )
    return files, tools.registry()


def _owner(tmp_path: Path, text: str, at: datetime) -> None:
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        _ = connection.execute(
            "INSERT OR IGNORE INTO conversations (id, title, created_at) VALUES (?, ?, ?)",
            ("fixture-chat", "chat", at.isoformat()),
        )
        _ = connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES (?, ?, 'user', ?, ?)",
            (f"m-{at.isoformat()}-{len(text)}", "fixture-chat", text, at.isoformat()),
        )


def _edit(registry: ToolRegistry, ops: list[JsonObject]) -> ToolResult:
    return asyncio.run(registry.call(RUN, "memory_edit", {"ops": list(ops)}))


def _forget(registry: ToolRegistry, key: str = "home-city") -> ToolResult:
    return _edit(registry, [{"kind": "remove", "key": key, "reason": "forget"}])


def test_1_forget_result_names_key_and_section_not_the_text(tmp_path: Path) -> None:
    _, registry = _setup(tmp_path)
    _owner(tmp_path, "bunu unut", BASE - timedelta(hours=1))
    result = _forget(registry)
    assert not result.is_error, result.text
    assert "Helsinki" not in result.text
    assert "home-city" in result.text and "About you" in result.text


def test_2_old_quote_does_not_lift_a_tombstone(tmp_path: Path) -> None:
    memory = MEMORY.replace("Lives in Helsinki.", "Lives at 5 Elm Street.").replace(
        "home-city", "home-address"
    )
    files, registry = _setup(tmp_path, memory)
    _owner(tmp_path, "I live at 5 Elm Street", BASE - timedelta(hours=2))
    _owner(tmp_path, "forget where I live", BASE - timedelta(hours=1))
    assert not _forget(registry, "home-address").is_error
    _owner(tmp_path, "thanks", BASE + timedelta(hours=1))
    result = _edit(
        registry,
        [
            {
                "kind": "add",
                "section": "About you",
                "key": "home-address",
                "text": "Lives at 5 Elm Street.",
                "source": "said",
                "quote": "I live at 5 Elm Street",
            }
        ],
    )
    assert result.is_error and "forgotten" in result.text
    assert "Elm" not in files.read().memory


def test_3_text_hash_spellings() -> None:
    base = text_hash("Lives at 5 Elm Street.")
    for variant in (
        "Lives at 5 Elm Street!",
        "Lives at 5 Elm Street .",
        "Lives at \uff15 Elm Street.",  # fullwidth 5
        "LIVES AT 5 ELM STREET",
        "  Lives   at 5 Elm Street...  ",
    ):
        assert text_hash(variant) == base, variant
    assert text_hash("Lives at 5 Elm St.") == text_hash("Lives at 5 Elm St")
    # Turkish dotted and dotless i name one text here; plain casefold
    # breaks İ into i plus a combining dot and would let it bypass.
    assert text_hash("İSTANBUL") == text_hash("istanbul") == text_hash("ISTANBUL")


def _writer_setup(
    tmp_path: Path, crash: Callable[[str], None] | None = None
) -> tuple[MemoryFiles, MemoryHistoryStore, MemoryWriter, list[datetime]]:
    templates = tmp_path / "defaults"
    templates.mkdir(exist_ok=True)
    (templates / "IDENTITY.md").write_text("- **Name:** Max\n", encoding="utf-8")
    (templates / "SOUL.md").write_text("soul\n", encoding="utf-8")
    (templates / "MEMORY.md").write_text(MEMORY, encoding="utf-8")
    files = MemoryFiles(tmp_path / "data", templates)
    files.ensure_seeded()
    store = MemoryHistoryStore(tmp_path / "data" / "maxd.sqlite3")
    clock = [BASE]
    writer = MemoryWriter(
        files,
        store,
        tmp_path / "backups",
        now=lambda: clock[0],
        crash=crash if crash is not None else lambda point: None,
    )
    return files, store, writer, clock


def _remove_op(text: str, at: datetime) -> Op:
    return Op(
        kind="remove",
        key="home-city",
        reason="forget",
        bases=(("home-city", line_hash(text)),),
        evidence_at=at,
    )


def test_4_second_forget_never_overwrites_the_first_tombstone(tmp_path: Path) -> None:
    files, store, writer, clock = _writer_setup(tmp_path)
    _ = writer.apply(
        (_remove_op("Lives in Helsinki.", BASE),), actor="chat", owner_messages=(), copy_keys=None
    )
    clock[0] = BASE + timedelta(hours=1)
    quote = "we moved, I live in Espoo now, save that"
    readd = Op(
        kind="add",
        section="About you",
        key="home-city",
        text="Live in Espoo.",
        source="said",
        quote=quote,
        evidence_at=clock[0],
    )
    _ = writer.apply((readd,), actor="chat", owner_messages=((quote, clock[0]),), copy_keys=None)
    assert "Espoo" in files.read().memory

    def crash(point: str) -> None:
        if point == "pending":
            raise RuntimeError("crash")

    _, _, crashing, _ = _writer_setup(tmp_path, crash)
    clock[0] = BASE + timedelta(hours=2)
    with pytest.raises(RuntimeError, match="crash"):
        _ = crashing.apply(
            (_remove_op("Live in Espoo.", clock[0]),),
            actor="chat",
            owner_messages=(),
            copy_keys=None,
        )
    _, store, recovered, _ = _writer_setup(tmp_path)
    recovered.reconcile()
    # The crashed second forget drops; the first tombstone survives.
    assert text_hash("Lives in Helsinki.") in {s.text_hash for s in store.tombstones()}
    # A successful second forget adds its own row; both texts stay blocked.
    _ = recovered.apply(
        (_remove_op("Live in Espoo.", clock[0]),), actor="chat", owner_messages=(), copy_keys=None
    )
    assert {s.text_hash for s in store.tombstones()} == {
        text_hash("Lives in Helsinki."),
        text_hash("Live in Espoo."),
    }


def test_5_update_move_and_second_forget_after_a_lifted_readd(tmp_path: Path) -> None:
    files, registry = _setup(tmp_path)
    _owner(tmp_path, "bunu unut", BASE - timedelta(hours=1))
    assert not _forget(registry).is_error
    quote = "we moved, I live in Espoo now, save that"
    _owner(tmp_path, quote, BASE + timedelta(hours=2))
    readd = _edit(
        registry,
        [
            {
                "kind": "add",
                "section": "About you",
                "key": "home-city",
                "text": "Live in Espoo.",
                "source": "said",
                "quote": quote,
            }
        ],
    )
    assert not readd.is_error, readd.text
    update = _edit(
        registry,
        [{"kind": "update", "key": "home-city", "text": "Lives in Vantaa.", "source": "said"}],
    )
    assert not update.is_error, update.text
    tea = _edit(
        registry,
        [
            {
                "kind": "add",
                "section": "Preferences",
                "key": "tea",
                "text": "Likes tea.",
                "source": "said",
            }
        ],
    )
    assert not tea.is_error, tea.text
    # The later commit must not blank the history written after the lift.
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        texts = [
            row[0]
            for row in connection.execute(
                "SELECT after_text FROM memory_changes WHERE after_text IS NOT NULL"
            ).fetchall()
        ]
    assert "Lives in Vantaa." in texts
    assert not any("Helsinki" in text for text in texts)
    move = _edit(registry, [{"kind": "move", "key": "home-city", "section": "Preferences"}])
    assert not move.is_error, move.text
    assert not _forget(registry).is_error
    assert "home-city" not in files.read().memory


def test_6_blanked_text_leaves_the_wal(tmp_path: Path) -> None:
    _, registry = _setup(tmp_path)
    _owner(tmp_path, "we moved, save the new city", BASE - timedelta(hours=1))
    update = _edit(
        registry,
        [{"kind": "update", "key": "home-city", "text": "Lives in Espoo.", "source": "said"}],
    )
    assert not update.is_error, update.text
    _owner(tmp_path, "forget where I live", BASE + timedelta(hours=1))
    holder = sqlite3.connect(tmp_path / "maxd.sqlite3")
    try:
        _ = holder.execute("SELECT COUNT(*) FROM memory_changes").fetchone()
        holder.commit()
        assert not _forget(registry).is_error
        wal = tmp_path / "maxd.sqlite3-wal"
        wal_bytes = wal.read_bytes() if wal.exists() else b""
        assert b"Espoo" not in wal_bytes
        assert b"Espoo" not in (tmp_path / "maxd.sqlite3").read_bytes()
    finally:
        holder.close()


def test_7_forget_scrubs_backups_and_says_so(tmp_path: Path) -> None:
    _, registry = _setup(tmp_path)
    back_up(tmp_path / "backups", "memory", MEMORY.encode(), BASE - timedelta(days=30))
    _owner(tmp_path, "bunu unut", BASE - timedelta(hours=1))
    result = _forget(registry)
    assert not result.is_error, result.text
    backups = list((tmp_path / "backups").glob("MEMORY-*.md"))
    assert backups
    assert all("Helsinki" not in path.read_text(encoding="utf-8") for path in backups)
    assert "rotate" not in result.text and "backup" in result.text


def test_8_forget_card_shows_key_and_count_only(tmp_path: Path) -> None:
    gate = _Gate()
    _, registry = _setup(tmp_path, gate=gate)
    _owner(tmp_path, "bunu unut", BASE - timedelta(hours=1))
    assert not _forget(registry).is_error
    target = gate.targets[-1]
    card = approval_presentation("memory_edit", "memory", target)
    shown = json.dumps(presentation_json(card)) + json.dumps(target_details(target))
    assert "Helsinki" not in shown
    assert "home-city" in shown and "1" in shown


def test_9_tidy_rewrite_keeps_a_deferred_forget(tmp_path: Path) -> None:
    filler = "".join(
        f"- Filler entry number {i} with some text. _said · 2026-12-01 · filler-{i}_\n"
        for i in range(400)
    )
    memory = MEMORY + filler
    files, store, writer, _ = _writer_setup(tmp_path)
    _ = (tmp_path / "data" / "MEMORY.md").write_text(memory, encoding="utf-8")

    def busy(batch_id: str, now: datetime) -> None:
        raise sqlite3.OperationalError("database is locked")

    real_commit = store.commit_batch
    store.commit_batch = busy  # type: ignore[method-assign]  # busy-database seam
    outcome = writer.apply(
        (_remove_op("Lives in Helsinki.", BASE),), actor="chat", owner_messages=(), copy_keys=None
    )
    store.commit_batch = real_commit  # type: ignore[method-assign]  # busy-database seam
    assert outcome.applied.rows and "Helsinki" not in files.read().memory

    consolidation = MemoryConsolidation(
        tmp_path / "data",
        files,
        PolicyStore(tmp_path / "data" / "maxd.sqlite3"),
        COOLDOWN,
        writer,
    )

    async def scenario() -> None:
        release = asyncio.Event()

        async def run() -> None:
            await release.wait()

        tasks: list[asyncio.Task[None]] = []

        def launch(snapshot: str) -> asyncio.Task[None]:
            task = asyncio.create_task(run())
            tasks.append(task)
            return task

        consolidation.start_with(launch, None, lambda: None)
        consolidation.changed(len(files.snapshot("memory").data))
        assert len(tasks) == 1
        # A tidy that re-adds the forgotten line is refused, not written.
        assert consolidation.rewrite(MEMORY) is not None
        assert "Helsinki" not in files.read().memory
        assert consolidation.rewrite("# Memory\n\n## About you\n\n- Tidy.\n") is None
        release.set()
        await tasks[0]

    asyncio.run(scenario())
    writer.reconcile()
    assert text_hash("Lives in Helsinki.") in {s.text_hash for s in store.tombstones()}
    with sqlite3.connect(tmp_path / "data" / "maxd.sqlite3") as connection:
        ops = connection.execute("SELECT op, state FROM memory_changes ORDER BY id").fetchall()
    assert ("tidy", "committed") in ops
    assert all(state == "committed" for _, state in ops)


def test_10_dry_run_refuses_forgotten_text_before_the_card(tmp_path: Path) -> None:
    gate = _Gate()
    _, registry = _setup(tmp_path, gate=gate)
    _owner(tmp_path, "bunu unut", BASE - timedelta(hours=1))
    assert not _forget(registry).is_error
    gate.targets.clear()
    result = _edit(
        registry,
        [
            {
                "kind": "add",
                "section": "About you",
                "key": "city-home",
                "text": "Lives in Helsinki.",
                "source": "said",
            }
        ],
    )
    assert result.is_error and "forgotten" in result.text
    assert gate.targets == []
    appended = asyncio.run(registry.call(RUN, "memory_append", {"text": "Lives in Helsinki."}))
    assert appended.is_error and "forgotten" in appended.text
    assert gate.targets == []
