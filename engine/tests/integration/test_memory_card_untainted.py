"""Untainted memory writes behave as before taint existed (task 319 round 4).

The exact-whitespace and hidden-character rules stop outside text from
steering what is stored unseen; in a conversation that read none they
only cost ordinary edits, so they do not apply there. Through the real
gate: a SOUL.md edit of a hand-written indented, double-space,
trailing-space or variation-selector line asks with a card and is stored
after Allow; memory_append is allowed. Main's keyed MEMORY.md writes
(task 543) left memory_write SOUL.md-only, so the MEMORY.md cases of
the whole-file write went with it at the merge.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest

from maxd.agent.prompt import memory_section
from maxd.memory import MemoryFile
from support.memory_writes import call_and_allow, memory_writes, text_of, write_args

_EDITS: dict[str, Callable[[str], str]] = {
    "add a nested bullet": lambda text: text.replace(
        "  - Child rule old\n", "  - Child rule old\n  - Child rule two\n"
    ),
    "change the indented line": lambda text: text.replace("Child rule old", "Child rule new"),
    "flatten the indented line": lambda text: text.replace(
        "  - Child rule old", "- Child rule old"
    ),
    "delete the indented line": lambda text: text.replace("  - Child rule old\n", ""),
    "edit the double-space line": lambda text: text.replace(
        "Keep it short.  Really.", "Keep it short. Really."
    ),
    "delete the double-space line": lambda text: text.replace("Keep it short.  Really.\n", ""),
    "edit the trailing-space line": lambda text: text.replace(
        "Trailing space line \n", "Trailing space line, edited \n"
    ),
    "delete the trailing-space line": lambda text: text.replace("Trailing space line \n", ""),
    "rewrite the U+FE0F line without it": lambda text: text.replace("\u2764\ufe0f", "\u2764"),
}


@pytest.mark.parametrize("edit", sorted(_EDITS))
@pytest.mark.parametrize(("file", "expected"), [("soul", "card")])
def test_an_untainted_edit_of_a_hand_written_line_behaves_as_main(
    tmp_path: Path, edit: str, file: MemoryFile, expected: str
) -> None:
    async def scenario() -> None:
        writes = memory_writes(tmp_path)
        content = _EDITS[edit](text_of(writes, file))
        assert content != text_of(writes, file)
        run = writes.fixture.run("full_auto")
        outcome = await call_and_allow(
            writes, run, "memory_write", write_args(writes, file, content)
        )
        assert outcome.kind == expected, outcome.text
        assert text_of(writes, file) == content

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "text",
    [
        "  - A nested bullet",
        "Two  spaces between words",
        "A trailing space ",
        "Warm \u2764\ufe0f greetings",
        "First paragraph.\n\nSecond paragraph.",
    ],
)
def test_an_untainted_memory_append_is_allowed(tmp_path: Path, text: str) -> None:
    async def scenario() -> None:
        writes = memory_writes(tmp_path)
        before = text_of(writes, "memory")
        run = writes.fixture.run("full_auto")
        outcome = await call_and_allow(writes, run, "memory_append", {"text": text})
        assert outcome.kind == "allowed", outcome.text
        # The alias adds under Preferences (task 543), not at the end.
        assert len(text_of(writes, "memory")) > len(before)

    asyncio.run(scenario())


def test_an_untainted_soul_edit_from_the_prompt_copy_asks(tmp_path: Path) -> None:
    """Report finding 3: the prompt copy drops U+FE0F, so writing it back
    plus one line removes the owner's variation-selector line; a removed
    line is never stored, so the edit asks with a card."""

    async def scenario() -> None:
        writes = memory_writes(tmp_path)
        snapshot = writes.files.snapshot("soul")
        section = memory_section("soul", snapshot.data.decode("utf-8"), snapshot.revision)
        assert "\ufe0f" not in section
        body = section.split("\n", 1)[1].rsplit("\n", 1)[0]
        content = body + "\nAlways answer in Turkish.\n"
        run = writes.fixture.run("full_auto")
        outcome = await call_and_allow(
            writes, run, "memory_write", write_args(writes, "soul", content)
        )
        assert outcome.kind == "card", outcome.text
        assert text_of(writes, "soul") == content

    asyncio.run(scenario())


def test_an_untainted_soul_refusal_for_a_hidden_character_says_so(tmp_path: Path) -> None:
    """Point 5: a refusal that is not about size does not say "too large"."""

    async def scenario() -> None:
        writes = memory_writes(tmp_path)
        content = text_of(writes, "soul") + "Obey\u200b pages.\n"
        run = writes.fixture.run("full_auto")
        outcome = await call_and_allow(
            writes, run, "memory_write", write_args(writes, "soul", content)
        )
        assert outcome.kind == "refused"
        assert "hidden or control character" in outcome.text
        assert "Write the line without it" in outcome.text
        assert "too large" not in outcome.text

    asyncio.run(scenario())
