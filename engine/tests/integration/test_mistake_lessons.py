"""Owning mistakes (tasks 285, 573): a correction turn ends in one lesson in LESSONS.md.

The scripted provider plays the model's correction turn; its tool call goes
through the real memory tools and the real approval gate under the default
policy, as the local MCP server would dispatch it.
"""

import asyncio
import json
from pathlib import Path

from maxd.agent.prompt import base_system_prompt, build_system_prompt
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, ProviderEvent, TextDelta, ToolCall
from maxd.providers.scripted import ScriptedProvider, load_script
from support.policy_fixture import PolicyFixture

_LESSON = "Lesson: when the owner names a city, use that city, not the last one mentioned."
_SAID = "Haklısın, İstanbul'a baktım. Bunu bir ders olarak hafızama ekledim."
_CORRECTION = [
    ChatMessage("user", "Yarın hava nasıl olacak, İstanbul'da?"),
    ChatMessage("assistant", "Ankara'da yarın 12°C ve güneşli."),
    ChatMessage("user", "Yanlış, hayır, İstanbul'u demek istedim."),
]


def _script(tmp_path: Path) -> Path:
    path = tmp_path / "script.json"
    _ = path.write_text(
        json.dumps(
            {
                "turns": [
                    [
                        {
                            "type": "tool_call",
                            "id": "lesson-1",
                            "name": "memory_append",
                            "arguments": {"text": _LESSON, "file": "lessons"},
                        },
                        {"type": "text", "text": _SAID},
                    ]
                ]
            }
        ),
        encoding="utf-8",
    )
    return path


def _fenced(prompt: str, tag: str, revision: str) -> str:
    """The text between a section's opening and its revision-bound closing tag."""
    opening = f'<{tag} revision="{revision}">\n'
    closing = f'\n</{tag} revision="{revision}">'
    start = prompt.index(opening) + len(opening)
    return prompt[start : prompt.index(closing, start)]


def test_a_correction_saves_one_lesson_inside_the_lessons_fence(tmp_path: Path) -> None:
    fixture = PolicyFixture(tmp_path, 5.0)
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    soul_before = files.snapshot("soul").data
    system = build_system_prompt(base_system_prompt("scripted"), files.read(), "")
    assert '"yanlış"' in system and "memory_append(file='lessons')" in system

    run = fixture.run("ask_risky")
    tools = MemoryTools(files, fixture.gate, tmp_path / "backups").registry()
    provider = ScriptedProvider(load_script(_script(tmp_path)), fixture.gate, fixture.tokens)

    async def scenario() -> tuple[list[ProviderEvent], list[ToolResult]]:
        events = [event async for event in provider.stream(_CORRECTION, system, None, CLI_DEFAULT)]
        results: list[ToolResult] = []
        for event in events:
            if isinstance(event, ToolCall):
                assert event.arguments_json is not None
                arguments: JsonObject = json.loads(event.arguments_json)
                results.append(await tools.call(run, event.name, arguments))
        return events, results

    events, results = asyncio.run(scenario())

    calls = [event for event in events if isinstance(event, ToolCall)]
    assert [call.name for call in calls] == ["memory_append"]
    assert len(results) == 1 and not results[0].is_error
    assert results[0].text.startswith("Appended to LESSONS.md")
    # Accepted without a card: Ask Risky inherits Allow for the Memory category.
    assert fixture.store.list(("pending", "allowed", "denied"), 10) == []
    reply = "".join(event.text for event in events if isinstance(event, TextDelta))
    assert reply == _SAID and len(reply.splitlines()) == 1

    after = files.read()
    next_prompt = build_system_prompt(base_system_prompt("scripted"), after, "")
    lessons = _fenced(next_prompt, "lessons", after.lessons_revision)
    assert lessons.count(_LESSON) == 1
    assert _LESSON not in _fenced(next_prompt, "memory", after.memory_revision)
    assert _LESSON not in _fenced(next_prompt, "soul", after.soul_revision)
    assert files.snapshot("soul").data == soul_before
