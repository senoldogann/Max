"""Tainted whole-file memory writes and the approval card (task 319 round 4).

Removed lines are never stored, so they are checked by length only;
each added line must be exactly what the card shows; and a new line the
diff never shows -- whitespace only, or split by a separator other than
a newline -- is refused before the card, so nothing is written.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.memory import MemoryFile
from support.memory_writes import (
    MemoryWrites,
    call_and_allow,
    memory_writes,
    text_of,
    write_args,
)
from support.policy_fixture import PolicyFixture

#: SOUL.md only: main's keyed MEMORY.md writes (task 543) left
#: memory_write SOUL.md-only; a tainted memory_edit is pinned in
#: test_conversation_taint_writes.
_FILES: list[MemoryFile] = ["soul"]

_REMOVALS: dict[str, Callable[[str], str]] = {
    "delete the indented line": lambda text: text.replace("  - Child rule old\n", ""),
    "replace the indented line": lambda text: text.replace(
        "  - Child rule old", "- Child rule new"
    ),
    "delete the double-space line": lambda text: text.replace("Keep it short.  Really.\n", ""),
    "replace the double-space line": lambda text: text.replace(
        "Keep it short.  Really.", "Keep it short. Really."
    ),
    "delete the trailing-space line": lambda text: text.replace("Trailing space line \n", ""),
    "delete the U+FE0F line": lambda text: text.replace("Show warmth \u2764\ufe0f always.\n", ""),
    "replace the U+FE0F line": lambda text: text.replace("\u2764\ufe0f", "\u2764"),
}

#: Whitespace that is not a newline or carriage return, 400 characters of
#: it cycled: what the round-4 report stored past a card showing two lines.
_WHITESPACE = [
    chr(code) for code in range(0x110000) if chr(code).isspace() and chr(code) not in "\n\r"
]
_PAYLOAD = "".join(_WHITESPACE[index % len(_WHITESPACE)] for index in range(400))
_SEPARATORS = ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029", "\r"]


def _tainted(fixture: PolicyFixture) -> RunContext:
    run = fixture.run("full_auto")
    run.taint.mark()
    return run


async def _write(writes: MemoryWrites, file: MemoryFile, content: str) -> tuple[str, str]:
    outcome = await call_and_allow(
        writes, _tainted(writes.fixture), "memory_write", write_args(writes, file, content)
    )
    return outcome.kind, outcome.text


@pytest.mark.parametrize("edit", sorted(_REMOVALS))
@pytest.mark.parametrize("file", _FILES)
def test_a_tainted_removal_of_a_hand_written_line_asks(
    tmp_path: Path, edit: str, file: MemoryFile
) -> None:
    async def scenario() -> None:
        writes = memory_writes(tmp_path)
        content = _REMOVALS[edit](text_of(writes, file))
        assert content != text_of(writes, file)
        kind, text = await _write(writes, file, content)
        assert kind == "card", text
        assert text_of(writes, file) == content

    asyncio.run(scenario())


@pytest.mark.parametrize("file", _FILES)
def test_a_tainted_clean_multi_line_addition_asks(tmp_path: Path, file: MemoryFile) -> None:
    async def scenario() -> None:
        writes = memory_writes(tmp_path)
        content = text_of(writes, file) + "Likes tea.\nLikes coffee.\n\nWalks at nine.\n"
        kind, text = await _write(writes, file, content)
        assert kind == "card", text
        assert text_of(writes, file) == content

    asyncio.run(scenario())


@pytest.mark.parametrize("line", ["Likes\ttea.", "Likes  tea.", "  - Likes tea.", "Likes tea. "])
@pytest.mark.parametrize("file", _FILES)
def test_a_tainted_added_line_with_odd_whitespace_is_refused(
    tmp_path: Path, file: MemoryFile, line: str
) -> None:
    async def scenario() -> None:
        writes = memory_writes(tmp_path)
        before = text_of(writes, file)
        content = before + "Likes coffee.\n" + line + "\nWalks at nine.\n"
        kind, text = await _write(writes, file, content)
        assert kind == "refused"
        assert "whitespace" in text and "longer" not in text
        assert text_of(writes, file) == before
        assert writes.fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


@pytest.mark.parametrize("file", _FILES)
def test_a_tainted_whitespace_only_line_is_refused(tmp_path: Path, file: MemoryFile) -> None:
    """Report finding 2: ``line_change`` drops whitespace-only lines, so the
    card showed two lines while 385 whitespace characters were stored."""

    async def scenario() -> None:
        writes = memory_writes(tmp_path)
        before = text_of(writes, file)
        for payload in (_PAYLOAD, " \t " * 20):
            content = before + "Owner likes tea\n" + payload + "\nOwner likes coffee\n"
            kind, text = await _write(writes, file, content)
            assert kind == "refused"
            assert "a line of only whitespace" in text
            assert text_of(writes, file) == before
        assert writes.fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


@pytest.mark.parametrize("separator", _SEPARATORS, ids=[f"U+{ord(s):04X}" for s in _SEPARATORS])
@pytest.mark.parametrize("file", _FILES)
def test_a_tainted_line_separator_other_than_a_newline_is_refused(
    tmp_path: Path, file: MemoryFile, separator: str
) -> None:
    async def scenario() -> None:
        writes = memory_writes(tmp_path)
        before = text_of(writes, file)
        content = before + "Owner likes tea" + separator + "Owner likes coffee\n"
        kind, text = await _write(writes, file, content)
        assert kind == "refused"
        assert "line break other than a newline" in text
        assert text_of(writes, file) == before
        assert writes.fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())
