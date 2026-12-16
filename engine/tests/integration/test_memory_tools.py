"""Integration test: memory tools write files the next run's prompt carries."""

import asyncio
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from maxd.agent.prompt import base_system_prompt, build_system_prompt
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.memory import MEMORY_BUDGET_BYTES, MemoryFiles
from maxd.memory.consolidation import COOLDOWN, MemoryConsolidation
from maxd.memory.files import MemoryFile, MemorySnapshot
from maxd.store.db import initialize_database
from maxd.store.policy import Policy, PolicyStore
from support.gates import FullAutoGate


def _templates(tmp_path: Path) -> Path:
    templates = tmp_path / "defaults"
    templates.mkdir()
    (templates / "IDENTITY.md").write_text("template identity\n", encoding="utf-8")
    (templates / "SOUL.md").write_text("template soul\n", encoding="utf-8")
    (templates / "MEMORY.md").write_text("# Memory\n", encoding="utf-8")
    return templates


def test_memory_tools_feed_the_next_system_prompt(tmp_path: Path) -> None:
    async def scenario() -> str:
        files = MemoryFiles(tmp_path / "data", _templates(tmp_path))
        files.ensure_seeded()
        registry = MemoryTools(
            files, FullAutoGate(), tmp_path / "backups", tmp_path / "data" / "maxd.sqlite3"
        ).registry()
        assert [spec.name for spec in registry.specs] == [
            "memory_write",
            "memory_edit",
            "memory_append",
        ]
        # The run writes against the revision its own prompt showed it.
        read = files.read()
        assert f'<soul revision="{read.soul_revision}">' in build_system_prompt("Base.", read, "")

        written = await registry.call(
            RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
            "memory_write",
            {"file": "soul", "revision": read.soul_revision, "content": "Answer in verse."},
        )
        assert not written.is_error
        assert "Tell the owner what changed in one sentence" in written.text

        appended = await registry.call(
            RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
            "memory_append",
            {"text": "The owner likes tea."},
        )
        assert not appended.is_error

        return build_system_prompt(base_system_prompt(), files.read(), "")

    prompt = asyncio.run(scenario())
    assert "\nAnswer in verse.\n</soul revision=" in prompt
    assert "- The owner likes tea. _note-" in prompt
    assert "template soul" not in prompt


def _on_loop() -> bool:
    try:
        _ = asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def test_memory_tool_writes_fsync_off_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each write syncs to disk, with its check and backup; a worker thread
    does it, never the loop. Task 543: both writes end in replace_locked."""
    replace = MemoryFiles.replace_locked
    seen: list[tuple[str, bool]] = []

    def spy_replace(
        files: MemoryFiles,
        file: MemoryFile,
        content: str,
        check: Callable[[], None] | None = None,
    ) -> MemorySnapshot:
        seen.append((file, _on_loop()))
        return replace(files, file, content, check)

    monkeypatch.setattr(MemoryFiles, "replace_locked", spy_replace)

    async def scenario() -> None:
        files = MemoryFiles(tmp_path / "data", _templates(tmp_path))
        files.ensure_seeded()
        registry = MemoryTools(
            files, FullAutoGate(), tmp_path / "backups", tmp_path / "data" / "maxd.sqlite3"
        ).registry()
        run = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
        revision = files.snapshot("soul").revision
        written = await registry.call(
            run, "memory_write", {"file": "soul", "revision": revision, "content": "Calm."}
        )
        appended = await registry.call(run, "memory_append", {"text": "Likes tea."})
        assert not written.is_error and not appended.is_error
        # The SOUL backup copy was taken on that worker thread too; an
        # append add is not a backup-due write (task 543).
        assert len(list((tmp_path / "backups").glob("SOUL-*.md"))) == 1
        assert list((tmp_path / "backups").glob("MEMORY-*.md")) == []

    asyncio.run(scenario())
    assert seen == [("soul", False), ("memory", False)]


class _UnreadablePolicyStore(PolicyStore):
    """A real store whose policy read hits a database error."""

    def read(self) -> Policy:
        raise sqlite3.OperationalError("database is locked")


def _never_launch(_snapshot: str) -> asyncio.Task[None]:
    raise AssertionError("the tidy must not launch when the policy is unreadable")


def _never_refuses() -> None:
    """The tidy refusal of a launcher that is not closing."""


def test_a_policy_read_failure_after_an_append_still_reports_success(tmp_path: Path) -> None:
    """Task 416 (state machine audit N-D-3): the post-write tidy
    notification read the policy outside its guard, so a database error
    there turned a committed append into a reported failure and invited
    a duplicate retry."""

    async def scenario() -> None:
        files = MemoryFiles(tmp_path / "data", _templates(tmp_path))
        files.ensure_seeded()
        # Over budget, so the append's size report reaches the policy read.
        (tmp_path / "data" / "MEMORY.md").write_text(
            "a" * (MEMORY_BUDGET_BYTES + 100) + "\n", encoding="utf-8"
        )
        policy = _UnreadablePolicyStore(tmp_path / "data" / "max.db")
        tools = MemoryTools(
            files, FullAutoGate(), tmp_path / "backups", tmp_path / "data" / "maxd.sqlite3"
        )
        consolidation = MemoryConsolidation(
            tmp_path / "data", files, policy, COOLDOWN, tools.writer
        )
        consolidation.start_with(_never_launch, None, _never_refuses)
        tools.on_memory_change(consolidation.changed)
        appended = await tools.registry().call(
            RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
            "memory_append",
            {"text": "The owner likes tea."},
        )
        assert not appended.is_error
        assert "Appended to MEMORY.md" in appended.text
        text = (tmp_path / "data" / "MEMORY.md").read_text(encoding="utf-8")
        assert text.count("- The owner likes tea.") == 1

    asyncio.run(scenario())


_HOME_CITY = "# Memory\n\n## About you\n\n- Lives in Helsinki. _said · 2026-12-01 · home-city_\n"
_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))


def _keyed_setup(tmp_path: Path) -> tuple[MemoryFiles, ToolRegistry]:
    files = MemoryFiles(tmp_path, _templates(tmp_path))
    files.ensure_seeded()
    _ = (tmp_path / "MEMORY.md").write_text(_HOME_CITY, encoding="utf-8")
    initialize_database(tmp_path / "maxd.sqlite3")
    tools = MemoryTools(files, FullAutoGate(), tmp_path / "backups", tmp_path / "maxd.sqlite3")
    return files, tools.registry()


def _owner_message(tmp_path: Path, text: str, created_at: str) -> None:
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        _ = connection.execute(
            "INSERT OR IGNORE INTO conversations (id, title, created_at) VALUES (?, ?, ?)",
            ("fixture-chat", "chat", created_at),
        )
        _ = connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES (?, ?, 'user', ?, ?)",
            (f"m-{created_at}", "fixture-chat", text, created_at),
        )


def _edit(registry: ToolRegistry, ops: list[JsonObject], run: RunContext = _RUN) -> ToolResult:
    return asyncio.run(registry.call(run, "memory_edit", {"ops": list(ops)}))  # type: ignore[arg-type]


def test_no_owner_message_readd_of_forgotten_text_is_refused(tmp_path: Path) -> None:
    """No stored owner message means evidence None, never a fabricated
    now: a quote cannot lift the forget, same key or a different one."""
    files, registry = _keyed_setup(tmp_path)
    _owner_message(tmp_path, "bunu unut", "2026-12-14T10:00:00+00:00")
    forgotten = _edit(registry, [{"kind": "remove", "key": "home-city", "reason": "forget"}])
    assert not forgotten.is_error
    no_owner = RunContext("no-owner", "full_auto", None, "no-owner-chat", ConversationTaint(False))
    quoted: JsonObject = {
        "kind": "add",
        "section": "About you",
        "key": "home-city",
        "text": "Lives in Helsinki.",
        "source": "said",
        "quote": "I live in Helsinki",
    }
    result = _edit(registry, [quoted], run=no_owner)
    assert result.is_error and "forgotten" in result.text
    renamed = dict(quoted, key="city-home")
    del renamed["quote"]
    result = _edit(registry, [renamed], run=no_owner)
    assert result.is_error and "forgotten" in result.text
    assert "Helsinki" not in files.read().memory


def test_no_owner_message_ordinary_add_still_proceeds(tmp_path: Path) -> None:
    files, registry = _keyed_setup(tmp_path)
    no_owner = RunContext("no-owner", "full_auto", None, "no-owner-chat", ConversationTaint(False))
    added = _edit(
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
        run=no_owner,
    )
    assert not added.is_error, added.text
    appended = asyncio.run(registry.call(no_owner, "memory_append", {"text": "Likes coffee."}))
    assert not appended.is_error, appended.text
    assert "Likes tea." in files.read().memory
    assert "Likes coffee." in files.read().memory


def test_memory_append_over_240_chars_refuses_by_name_and_points_to_memory_edit(
    tmp_path: Path,
) -> None:
    files, registry = _keyed_setup(tmp_path)
    result = asyncio.run(registry.call(_RUN, "memory_append", {"text": "x" * 241}))
    assert result.is_error and "too_long" in result.text
    assert "memory_edit" in result.text
    assert files.read().memory == _HOME_CITY


def test_memory_append_contact_and_send_triggers_refuse_by_name_and_point_to_memory_edit(
    tmp_path: Path,
) -> None:
    files, registry = _keyed_setup(tmp_path)
    for text in ("Email ayse@example.com for updates.", "Send to Ayse the weekly report."):
        result = asyncio.run(registry.call(_RUN, "memory_append", {"text": text}))
        assert result.is_error and "needs_quote" in result.text, text
        assert "memory_edit" in result.text, text
    assert files.read().memory == _HOME_CITY
