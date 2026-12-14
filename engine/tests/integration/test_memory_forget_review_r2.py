"""Task 543 review, round 2 (review-543-r2): forget keeps its promise.

One regression test per finding: an unrelated later owner sentence
lifting a forget, forgotten text left in history under other keys,
older versions of a forgotten entry left in backups, a key changed
earlier in the same turn refused as stale evidence, and the tidy-start
backup taken outside the write lock.
"""

import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory import consolidation as consolidation_module
from maxd.memory import files as files_module
from maxd.memory.backups import back_up, scrub_backups
from maxd.memory.consolidation import COOLDOWN, MemoryConsolidation
from maxd.memory.writer import MemoryWriter
from maxd.store.db import initialize_database
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate

RUN = RunContext("fixture", "full_auto", None, "fixture-chat")
ADDRESS = (
    "# Memory\n\n## About you\n\n- Lives at 5 Elm Street. _said · 2026-12-01 · home-address_\n"
)
CITY = "# Memory\n\n## About you\n\n- Lives in Helsinki. _said · 2026-12-01 · home-city_\n"
BASE = datetime.now(UTC)


def _setup(tmp_path: Path, memory: str) -> tuple[MemoryFiles, ToolRegistry]:
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    _ = (tmp_path / "MEMORY.md").write_text(memory, encoding="utf-8")
    initialize_database(tmp_path / "maxd.sqlite3")
    tools = MemoryTools(files, FullAutoGate(), tmp_path / "backups", tmp_path / "maxd.sqlite3")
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


def _forget(registry: ToolRegistry, key: str) -> ToolResult:
    return _edit(registry, [{"kind": "remove", "key": key, "reason": "forget"}])


def _add(key: str, text: str, quote: str | None = None) -> JsonObject:
    op: JsonObject = {
        "kind": "add",
        "section": "About you",
        "key": key,
        "text": text,
        "source": "said",
    }
    if quote is not None:
        op["quote"] = quote
    return op


def _history_texts(tmp_path: Path) -> list[str]:
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        rows = connection.execute("SELECT before_text, after_text FROM memory_changes").fetchall()
    return [text for row in rows for text in row if text]


def test_unrelated_later_owner_message_does_not_lift_a_forget(tmp_path: Path) -> None:
    """review-543-r2 finding 1: any later owner sentence lifted a forget."""
    files, registry = _setup(tmp_path, ADDRESS)
    _owner(tmp_path, "forget where I live", BASE - timedelta(hours=1))
    assert not _forget(registry, "home-address").is_error
    _owner(tmp_path, "thanks, that is great", BASE + timedelta(hours=1))
    for key in ("home-address", "address"):
        result = _edit(
            registry, [_add(key, "Lives at 5 Elm Street.", quote="thanks, that is great")]
        )
        assert result.is_error and "forgotten" in result.text, result.text
    assert "Elm" not in files.read().memory
    # A newer quote that spells out the fact itself still lifts it.
    _owner(tmp_path, "please remember: lives at 5 Elm Street", BASE + timedelta(hours=2))
    lifted = _edit(
        registry,
        [_add("home-address", "Lives at 5 Elm Street.", quote="lives at 5 Elm Street")],
    )
    assert not lifted.is_error, lifted.text
    assert "Elm" in files.read().memory


def test_forget_blanks_the_same_text_under_other_keys(tmp_path: Path) -> None:
    """review-543-r2 finding 2: history under other keys kept the text."""
    _, registry = _setup(tmp_path, CITY)
    _owner(tmp_path, "update my city entry", BASE - timedelta(hours=1))
    outdated = _edit(registry, [{"kind": "remove", "key": "home-city", "reason": "outdated"}])
    assert not outdated.is_error, outdated.text
    assert not _edit(registry, [_add("city", "Lives in Helsinki.")]).is_error
    _owner(tmp_path, "forget my city", BASE + timedelta(hours=1))
    assert not _forget(registry, "city").is_error
    assert not any("Helsinki" in text for text in _history_texts(tmp_path))
    assert b"Helsinki" not in (tmp_path / "maxd.sqlite3").read_bytes()


def test_forget_scrubs_older_versions_from_backups(tmp_path: Path) -> None:
    """review-543-r2 finding 3: a backup kept an older version of the key."""
    files, registry = _setup(tmp_path, "# Memory\n\n## About you\n\n- Lives in Helsinki\n")
    _owner(tmp_path, "I live in Kallio now", BASE - timedelta(hours=1))
    update = _edit(
        registry,
        [
            {
                "kind": "update",
                "key": "l-640ec2",
                "text": "Lives in Helsinki, Kallio.",
                "source": "said",
            }
        ],
    )
    assert not update.is_error, update.text
    backups = list((tmp_path / "backups").glob("MEMORY-*.md"))
    assert any("- Lives in Helsinki\n" in path.read_text(encoding="utf-8") for path in backups)
    _owner(tmp_path, "forget where I live", BASE + timedelta(hours=1))
    result = _forget(registry, "l-640ec2")
    assert not result.is_error, result.text
    assert "Helsinki" not in files.read().memory
    for path in (tmp_path / "backups").glob("MEMORY-*.md"):
        assert "Helsinki" not in path.read_text(encoding="utf-8")


def test_scrub_matches_by_key_and_by_text_hash(tmp_path: Path) -> None:
    """review-543-r2 finding 3: a respelled or hand-edited version stayed."""
    directory = tmp_path / "backups"
    copy = (
        "# Memory\n\n## About you\n\n"
        "- LIVES IN HELSINKI!\n"
        "- Lives in Turku. _said · 2026-12-01 · home-city_\n"
        "- Likes tea. _said · 2026-12-01 · tea_\n"
    )
    back_up(directory, "memory", copy.encode(), BASE)
    scrub_backups(directory, ("Lives in Helsinki.",), frozenset({"home-city"}))
    (kept,) = directory.glob("MEMORY-*.md")
    text = kept.read_text(encoding="utf-8")
    assert "HELSINKI" not in text and "Turku" not in text and "Likes tea." in text


def test_same_turn_change_then_update_and_forget(tmp_path: Path) -> None:
    """review-543-r2 finding 4: same-turn changes were refused as stale."""
    files, registry = _setup(tmp_path, CITY)
    _owner(tmp_path, "I live in Oslo now... no wait, forget it", BASE - timedelta(hours=1))
    assert not _edit(registry, [_add("city", "Lives in Oslo.")]).is_error
    update = _edit(
        registry,
        [{"kind": "update", "key": "city", "text": "Lives in Oslo, Norway.", "source": "said"}],
    )
    assert not update.is_error, update.text
    forget = _forget(registry, "city")
    assert not forget.is_error, forget.text
    assert "Oslo" not in files.read().memory


def test_remove_is_never_refused_as_stale_evidence(tmp_path: Path) -> None:
    """review-543-r2 finding 4: forgetting must always be possible."""
    files, registry = _setup(tmp_path, CITY)
    _owner(tmp_path, "I live in Oslo now", BASE + timedelta(hours=2))
    assert not _edit(registry, [_add("city", "Lives in Oslo.")]).is_error
    # An older message is the newest one this check sees for the forget.
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        _ = connection.execute("DELETE FROM messages")
    _owner(tmp_path, "forget that", BASE - timedelta(hours=2))
    forget = _forget(registry, "city")
    assert not forget.is_error, forget.text
    assert "Oslo" not in files.read().memory


def test_tidy_start_backup_is_taken_under_the_write_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-543-r2 finding 5: the tidy backup raced a forget's scrub."""
    filler = "".join(
        f"- Filler entry number {i} with some text. _said · 2026-12-01 · filler-{i}_\n"
        for i in range(400)
    )
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    _ = (tmp_path / "MEMORY.md").write_text(CITY + filler, encoding="utf-8")
    store = MemoryHistoryStore(tmp_path / "maxd.sqlite3")
    writer = MemoryWriter.production(files, store, tmp_path / "backups")
    held: list[bool] = []

    def recording_back_up(*args: object) -> None:
        free = files_module._WRITES.acquire(blocking=False)  # pyright: ignore[reportPrivateUsage]
        if free:
            files_module._WRITES.release()  # pyright: ignore[reportPrivateUsage]
        held.append(not free)

    monkeypatch.setattr(consolidation_module, "back_up", recording_back_up)
    consolidation = MemoryConsolidation(
        tmp_path, files, PolicyStore(tmp_path / "maxd.sqlite3"), COOLDOWN, writer
    )

    async def scenario() -> None:
        async def run() -> None:
            return None

        tasks: list[asyncio.Task[None]] = []

        def launch(snapshot: str) -> asyncio.Task[None]:
            task = asyncio.create_task(run())
            tasks.append(task)
            return task

        consolidation.start_with(launch, None, lambda: None)
        consolidation.changed(len(files.snapshot("memory").data))
        assert len(tasks) == 1
        await tasks[0]

    asyncio.run(scenario())
    assert held == [True]
