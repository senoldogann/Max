"""Task 543: memory_edit through the real tools, store and files.

The design properties are named one test each:
all-or-nothing, at most five ops, base checked after the gate, a forgotten
key cannot return on older evidence, forget blanks history, backups keep
ten latest plus seven daily, scheduled runs refused, secrets refused,
ambiguous keys refused, unchanged writes nothing.
"""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.agent.prompt import base_system_prompt, build_system_prompt
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.api.run_execute import RunPlan, keep_event, owner_prompt
from maxd.api.run_stream import stream_run
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import CLI_DEFAULT, ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    StreamEvent,
    TextDelta,
    ToolCall,
)
from maxd.providers.scripted import ScriptedProvider, load_script
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
from maxd.store.db import initialize_database
from support.gates import FullAutoGate
from support.policy_fixture import PolicyFixture

RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
MEMORY = "# Memory\n\n## About you\n\n- Lives in Helsinki. _said · 2026-12-01 · home-city_\n"


def _setup(tmp_path: Path, memory: str = MEMORY) -> tuple[MemoryFiles, MemoryTools, ToolRegistry]:
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    _ = (tmp_path / "MEMORY.md").write_text(memory, encoding="utf-8")
    initialize_database(tmp_path / "maxd.sqlite3")
    tools = MemoryTools(files, FullAutoGate(), tmp_path / "backups", tmp_path / "maxd.sqlite3")
    return files, tools, tools.registry()


def _owner_message(tmp_path: Path, text: str, created_at: str, chat: str = "fixture-chat") -> None:
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        _ = connection.execute(
            "INSERT OR IGNORE INTO conversations (id, title, created_at) VALUES (?, ?, ?)",
            (chat, "chat", created_at),
        )
        _ = connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES (?, ?, 'user', ?, ?)",
            (f"m-{created_at}-{len(text)}", chat, text, created_at),
        )


def _edit(registry: ToolRegistry, ops: list[JsonObject], run: RunContext = RUN) -> ToolResult:
    return asyncio.run(registry.call(run, "memory_edit", {"ops": list(ops)}))  # type: ignore[arg-type]


def test_all_or_nothing(tmp_path: Path) -> None:
    files, _, registry = _setup(tmp_path)
    result = _edit(
        registry,
        [
            {
                "kind": "add",
                "section": "Preferences",
                "key": "tea",
                "text": "Likes tea.",
                "source": "said",
            },
            {"kind": "update", "key": "missing", "text": "Nope.", "source": "said"},
        ],
    )
    assert result.is_error and "unknown_key" in result.text
    assert "Likes tea" not in files.read().memory


def test_at_most_five_ops(tmp_path: Path) -> None:
    files, _, registry = _setup(tmp_path)
    ops: list[JsonObject] = [
        {
            "kind": "add",
            "section": "Preferences",
            "key": f"note-{i}",
            "text": f"Fact {i}.",
            "source": "said",
        }
        for i in range(6)
    ]
    result = _edit(registry, ops)
    assert result.is_error and "too_many_ops" in result.text
    assert "Fact 0" not in files.read().memory


def test_base_checked_after_the_gate(tmp_path: Path) -> None:
    files, tools, _ = _setup(tmp_path)

    class OwnerSavesWhileAsking:
        async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
            _ = tools.writer.owner_save(
                "memory",
                MEMORY.replace("Helsinki", "Tampere"),
                files.snapshot("memory").sha256,
            )
            return GateDecision(True)

        def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
            return False

    asking = MemoryTools(
        files,
        OwnerSavesWhileAsking(),
        tmp_path / "backups",
        tmp_path / "maxd.sqlite3",
    )
    result = _edit(
        asking.registry(),
        [{"kind": "update", "key": "home-city", "text": "Lives in Espoo.", "source": "said"}],
    )
    assert result.is_error and "stale_base" in result.text
    assert "Tampere" in files.read().memory
    assert "Espoo" not in files.read().memory


def test_forgotten_key_cannot_return_on_older_evidence(tmp_path: Path) -> None:
    files, _, registry = _setup(tmp_path)
    _owner_message(tmp_path, "bunu unut", "2026-12-14T10:00:00+00:00")
    forgotten = _edit(registry, [{"kind": "remove", "key": "home-city", "reason": "forget"}])
    assert not forgotten.is_error
    assert "past chats" in forgotten.text
    # An older chat re-teaches it, same key and then a different key.
    old = RunContext("old", "full_auto", None, "old-chat", ConversationTaint(False))
    _owner_message(tmp_path, "I live in Helsinki", "2026-12-01T10:00:00+00:00", "old-chat")
    for key in ("home-city", "city-home"):
        result = _edit(
            registry,
            [
                {
                    "kind": "add",
                    "section": "About you",
                    "key": key,
                    "text": "Lives in Helsinki.",
                    "source": "said",
                }
            ],
            run=old,
        )
        assert result.is_error and "forgotten" in result.text, key
    assert "Helsinki" not in files.read().memory


def test_forget_blanks_history(tmp_path: Path) -> None:
    _, _, registry = _setup(tmp_path)
    _ = _edit(
        registry,
        [{"kind": "update", "key": "home-city", "text": "Lives in Espoo.", "source": "said"}],
    )
    _ = _edit(registry, [{"kind": "remove", "key": "home-city", "reason": "forget"}])
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        rows = connection.execute("SELECT before_text, after_text FROM memory_changes").fetchall()
        stones = connection.execute("SELECT kind FROM memory_tombstones").fetchall()
    assert rows and all(row == (None, None) for row in rows)
    assert stones == [("forget",)]


def test_scheduled_runs_refused_every_memory_write(tmp_path: Path) -> None:
    files, _, registry = _setup(tmp_path)
    scheduled = RunContext(
        "sched", "full_auto", "schedule-1", "fixture-chat", ConversationTaint(False)
    )
    calls: list[tuple[str, JsonObject]] = [
        (
            "memory_edit",
            {
                "ops": [
                    {
                        "kind": "add",
                        "section": "Preferences",
                        "key": "tea",
                        "text": "Likes tea.",
                        "source": "said",
                    }
                ]
            },
        ),
        ("memory_append", {"text": "Likes tea."}),
        (
            "memory_write",
            {"file": "soul", "revision": files.snapshot("soul").revision, "content": "Calm."},
        ),
    ]
    for tool, arguments in calls:
        result = asyncio.run(registry.call(scheduled, tool, arguments))
        assert result.is_error and "Scheduled runs cannot write memory" in result.text, tool
    # Review-423: a scheduled write naming no known file gets the usage
    # refusal, never a step recorded under SOUL.md; an IDENTITY.md one
    # records under its own name.
    unknown: JsonObject = {"file": "memory", "revision": "0" * 16, "content": "Calm."}
    result = asyncio.run(registry.call(scheduled, "memory_write", unknown))
    assert result.is_error and "writes IDENTITY.md or SOUL.md only" in result.text
    assert result.refusal is None
    identity: JsonObject = {
        "file": "identity",
        "revision": files.snapshot("identity").revision,
        "content": "Calm.",
    }
    result = asyncio.run(registry.call(scheduled, "memory_write", identity))
    assert result.is_error and "Scheduled runs cannot write memory" in result.text
    assert result.refusal is not None and result.refusal.title_args.file == "IDENTITY.md"
    assert "Likes tea" not in files.read().memory


def test_secret_refused(tmp_path: Path) -> None:
    files, _, registry = _setup(tmp_path)
    result = _edit(
        registry,
        [
            {
                "kind": "add",
                "section": "How-to",
                "key": "api-key",
                "text": "The key is sk-1234567890abcdef.",
                "source": "said",
            }
        ],
    )
    assert result.is_error and "secret" in result.text
    assert "sk-" not in files.read().memory


def test_ambiguous_key_refused(tmp_path: Path) -> None:
    memory = MEMORY + "- Lives in Espoo. _said · 2026-12-02 · home-city_\n"
    files, _, registry = _setup(tmp_path, memory)
    result = _edit(
        registry,
        [{"kind": "update", "key": "home-city", "text": "Lives in Vantaa.", "source": "said"}],
    )
    assert result.is_error and "ambiguous_key" in result.text
    assert "Vantaa" not in files.read().memory


def test_unchanged_writes_nothing(tmp_path: Path) -> None:
    files, _, registry = _setup(tmp_path)
    before = files.snapshot("memory").sha256
    result = _edit(
        registry,
        [{"kind": "update", "key": "home-city", "text": "Lives in Helsinki.", "source": "said"}],
    )
    assert not result.is_error and "unchanged" in result.text
    assert files.snapshot("memory").sha256 == before
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM memory_changes").fetchone() == (0,)


def test_append_alias_adds_into_preferences_with_note_key(tmp_path: Path) -> None:
    files, _, registry = _setup(tmp_path)
    result = asyncio.run(registry.call(RUN, "memory_append", {"text": "Likes tea."}))
    assert not result.is_error
    memory = files.read().memory
    assert "## Preferences" in memory
    assert "- Likes tea. _said · " in memory and " · note-" in memory
    again = asyncio.run(registry.call(RUN, "memory_append", {"text": "Likes tea."}))
    assert not again.is_error
    assert files.read().memory.count("Likes tea.") == 1


def test_cut_prompt_copy_handshake_for_outside_key(tmp_path: Path) -> None:
    filler = "".join(
        f"- Filler entry number {i} with some text. _said · 2026-12-01 · filler-{i}_\n"
        for i in range(400)
    )
    memory = (
        "# Memory\n\n## About you\n\n"
        + filler
        + ("- Lives in Helsinki. _said · 2026-12-01 · home-city_\n")
    )
    files, _, registry = _setup(tmp_path, memory)
    # filler-300 sits in the cut middle (head ends near 224, tail starts
    # near 327); filler-200 is inside the head and needs no handshake.
    ops: list[JsonObject] = [
        {"kind": "update", "key": "filler-300", "text": "Filler changed.", "source": "said"}
    ]
    first = _edit(registry, ops)
    assert first.is_error and "full current text" in first.text
    assert "Filler changed" not in files.read().memory
    second = _edit(registry, ops)
    assert not second.is_error, second.text
    assert "Filler changed." in files.read().memory


def _scripted(
    tmp_path: Path, turns: list[list[dict[str, object]]]
) -> tuple[MemoryFiles, ToolRegistry, ScriptedProvider]:
    fixture = PolicyFixture(tmp_path, 5.0)
    files, _, registry = _setup(tmp_path)
    script = tmp_path / "script.json"
    _ = script.write_text(json.dumps({"turns": turns}), encoding="utf-8")
    provider = ScriptedProvider(load_script(script), fixture.gate, fixture.tokens)
    return files, registry, provider


def _run_turn(
    registry: ToolRegistry, provider: ScriptedProvider, owner_text: str
) -> tuple[str, list[ToolResult]]:
    async def scenario() -> tuple[str, list[ToolResult]]:
        events = [
            event
            async for event in provider.stream(
                [ChatMessage("user", owner_text)], "system", None, CLI_DEFAULT
            )
        ]
        results: list[ToolResult] = []
        for event in events:
            if isinstance(event, ToolCall):
                assert event.arguments_json is not None
                results.append(
                    await registry.call(RUN, event.name, json.loads(event.arguments_json))
                )
        reply = "".join(event.text for event in events if isinstance(event, TextDelta))
        return reply, results

    return asyncio.run(scenario())


def _tool_turn(name: str, arguments: dict[str, object], reply: str) -> list[dict[str, object]]:
    return [
        {"type": "tool_call", "id": "call-1", "name": name, "arguments": arguments},
        {"type": "text", "text": reply},
    ]


def test_scripted_helsinki_then_espoo_updates_one_entry(tmp_path: Path) -> None:
    files, registry, provider = _scripted(
        tmp_path,
        [
            _tool_turn(
                "memory_edit",
                {
                    "ops": [
                        {
                            "kind": "add",
                            "section": "About you",
                            "key": "home-city",
                            "text": "Lives in Helsinki.",
                            "source": "said",
                        }
                    ]
                },
                "Noted: Helsinki.",
            ),
            _tool_turn(
                "memory_edit",
                {
                    "ops": [
                        {
                            "kind": "update",
                            "key": "home-city",
                            "text": "Lives in Espoo.",
                            "source": "said",
                        }
                    ]
                },
                "Updated: Espoo.",
            ),
        ],
    )
    # Start from the shipped template, no home-city yet.
    _ = (tmp_path / "MEMORY.md").write_text("# Memory\n", encoding="utf-8")
    now = datetime.now(UTC)
    _owner_message(tmp_path, "I live in Helsinki", (now - timedelta(minutes=2)).isoformat())
    _, first = _run_turn(registry, provider, "I live in Helsinki")
    _owner_message(tmp_path, "we moved to Espoo", (now + timedelta(minutes=1)).isoformat())
    _, second = _run_turn(registry, provider, "we moved to Espoo")
    assert not first[0].is_error and not second[0].is_error
    memory = files.read().memory
    assert memory.count("home-city") == 1
    assert "Lives in Espoo." in memory and "Helsinki" not in memory


def test_scripted_temporary_fact_stores_nothing(tmp_path: Path) -> None:
    files, registry, provider = _scripted(
        tmp_path,
        [[{"type": "text", "text": "İyi yolculuklar!"}]],
    )
    prompt = build_system_prompt(base_system_prompt(), files.read(), "")
    assert "never a temporary fact" in prompt
    before = files.read().memory
    reply, results = _run_turn(registry, provider, "bu hafta İstanbul'dayım")
    assert reply and results == []
    assert files.read().memory == before


def test_scripted_secret_stores_nothing(tmp_path: Path) -> None:
    files, registry, provider = _scripted(
        tmp_path,
        [
            _tool_turn(
                "memory_edit",
                {
                    "ops": [
                        {
                            "kind": "add",
                            "section": "How-to",
                            "key": "api-key",
                            "text": "Key sk-1234567890abcdef.",
                            "source": "said",
                        }
                    ]
                },
                "I cannot store that.",
            )
        ],
    )
    _, results = _run_turn(registry, provider, "my key is sk-1234567890abcdef")
    assert results[0].is_error
    assert "sk-" not in files.read().memory


def test_scripted_bunu_unut_forgets(tmp_path: Path) -> None:
    files, registry, provider = _scripted(
        tmp_path,
        [
            _tool_turn(
                "memory_edit",
                {"ops": [{"kind": "remove", "key": "home-city", "reason": "forget"}]},
                "Unuttum; eski sohbetlerde kalmış olabilir.",
            )
        ],
    )
    _owner_message(tmp_path, "bunu unut", "2026-12-14T10:00:00+00:00")
    _, results = _run_turn(registry, provider, "bunu unut")
    assert not results[0].is_error
    assert "past chats" in results[0].text
    assert "home-city" not in files.read().memory


def test_owner_edit_during_a_run_is_not_overwritten(tmp_path: Path) -> None:
    """Dot audit (task 729): the run read Helsinki, the owner saved
    Tampere through the editor (the PUT path) while the run was open,
    and the run's update then overwrote it because the op's base came
    from the current file, not the run-visible snapshot. The conflicting
    key must refuse as stale_base before the gate; an unrelated key the
    owner did not touch still writes, and the run may then update that
    key again (its own write advances what it has seen)."""
    memory = MEMORY + "\n## Preferences\n\n- Prices in euros. _said · 2026-12-01 · prices-euros_\n"
    files, _, _ = _setup(tmp_path, memory)
    checks: list[str] = []

    class CountingGate:
        async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
            checks.append(tool)
            return GateDecision(True)

        def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
            return False

    tools = MemoryTools(files, CountingGate(), tmp_path / "backups", tmp_path / "maxd.sqlite3")
    registry = tools.registry()
    settings = Settings(data_dir=tmp_path)
    conversation = ConversationStore(settings.database_path).create_conversation("fixture-chat")
    record = RunStore(settings.database_path).create_run(conversation.id)
    run = RunContext(record.id, "full_auto", None, conversation.id, ConversationTaint(False))
    results: list[ToolResult] = []

    class OwnerEditsMidRun:
        async def stream(
            self,
            messages: list[ChatMessage],
            system_prompt: str,
            mcp: McpConnection | None,
            choice: ModelChoice,
        ) -> AsyncIterator[StreamEvent]:
            assert "Lives in Helsinki." in system_prompt
            # The synthetic owner edit, through the same writer the
            # document PUT uses, while this run is still open.
            _ = tools.writer.owner_save(
                "memory",
                memory.replace("Helsinki", "Tampere"),
                files.snapshot("memory").sha256,
            )
            for key, text in (
                ("home-city", "Lives in Espoo."),
                ("prices-euros", "Prices in dollars."),
                ("prices-euros", "Prices in pounds."),
            ):
                results.append(
                    await registry.call(
                        run,
                        "memory_edit",
                        {"ops": [{"kind": "update", "key": key, "text": text, "source": "said"}]},
                    )
                )
            yield TextDelta("done")
            yield Done()

    plan = RunPlan(
        prompt=lambda: owner_prompt(
            tmp_path,
            base_system_prompt(),
            lambda: datetime.now(UTC),
            lambda: "Europe/Helsinki",
            [ChatMessage("user", "we moved")],
        ),
        access=None,
        keep=keep_event,
        choice=CLI_DEFAULT,
    )
    outcome = asyncio.run(stream_run(settings, OwnerEditsMidRun(), run, plan, None))
    assert isinstance(outcome.event, Done)
    assert results[0].is_error and "stale_base" in results[0].text
    assert not results[1].is_error and not results[2].is_error
    # The stale op never reached the gate; the two writes did.
    assert checks == ["memory_edit", "memory_edit"]
    final = files.read().memory
    assert "Lives in Tampere." in final and "Espoo" not in final
    assert "Prices in pounds." in final
