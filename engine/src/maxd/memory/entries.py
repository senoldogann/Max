"""The pure core of MEMORY.md entries: parse, render, prompt copy, apply.

An entry is a top-level ``- `` bullet under one of the seven known headings,
outside a fenced code block, or a loose bullet under no ``##`` heading at all.
Everything else in the file is kept byte for byte: ``render(parse(text))`` is
``text`` for every input. The pure apply every writer (chat, reflection,
review) goes through is :func:`maxd.memory.entry_ops.apply_ops`; content
refusals are in :mod:`maxd.memory.entry_content`.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

#: The seven headings, in file order.
SECTIONS = ("About you", "Preferences", "People", "Projects", "Routines", "How-to", "Lessons")
MAX_TEXT_CHARS = 240
MAX_KEY_CHARS = 40

Actor = Literal["chat", "reflection", "review"]
OpKind = Literal["add", "update", "move", "remove", "merge"]

#: One owner message with the time it was sent. The time is part of the
#: evidence: a quote lifts a forget only when the message carrying it
#: was sent after the forget, never on the chat's latest message alone.
type OwnerMessage = tuple[str, datetime]


@dataclass(frozen=True, slots=True)
class Op:
    """One memory operation, with ``bases`` and ``evidence_at`` engine-filled.

    ``bases`` pairs each targeted key with the first 16 hex of SHA-256 of
    that key's line text in the snapshot the writer was handed.
    ``evidence_at`` is the supporting owner message's ``created_at`` (none
    for review, or when the chat has no stored owner message; never a
    fabricated now, which could lift a forget). ``quote`` is a verbatim
    owner quote when one is carried.
    """

    kind: OpKind
    section: str | None = None
    key: str | None = None
    keys: tuple[str, ...] = ()
    text: str | None = None
    source: str | None = None
    quote: str | None = None
    reason: str | None = None
    bases: tuple[tuple[str, str], ...] = ()
    evidence_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class KeyRecord:
    """What the store knows about one key hash: newest evidence and tombstone."""

    last_evidence_at: datetime | None = None
    tombstone_kind: str | None = None  # "forget" or "undo"
    forgotten_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Row:
    """One applied op, for the history the caller writes."""

    index: int
    op: str
    key: str
    section: str | None
    section_before: str | None
    before: str | None
    after: str | None
    source: str | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class Dropped:
    """One op that did not apply, and the named reason. Index None is the batch."""

    index: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class Applied:
    """New text, rows, dropped; ``before_text``: file applied to (2b)."""

    text: str
    rows: tuple[Row, ...]
    dropped: tuple[Dropped, ...]
    before_text: str = ""


_KEY_SHAPE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+){0,5}")
_TAIL = re.compile(
    r"- (?P<text>\S(?:.*\S)?) _(?P<source>said|work) · "
    r"(?P<date>\d{4}-\d{2}-\d{2}) · (?P<key>[a-z0-9]+(?:-[a-z0-9]+){0,5})_$"
)
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")


@dataclass(frozen=True, slots=True)
class Entry:
    """One addressable line: its key, text and where it sits."""

    key: str
    text: str
    section: str | None  # None is a loose line, under no ## heading
    source: str | None  # None when the line has no tail yet
    date: date | None
    line: int
    derived: bool  # the key came from the text, not a tail


@dataclass(frozen=True, slots=True)
class ParsedMemory:
    """A file split into lines (endings kept) and the entries among them."""

    lines: tuple[str, ...]
    entries: tuple[Entry, ...]
    headings: tuple[tuple[str, int], ...]  # known heading, line index


def derived_key(text: str) -> str:
    """The address of a tail-less line: ``l-`` and 6 hex of its text hash."""
    return "l-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:6]


def line_hash(text: str) -> str:
    """The ``base`` value for a line text: first 16 hex of its SHA-256."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def entry_bases(text: str) -> tuple[tuple[str, str | None], ...]:
    """Each key's base in ``text``: its line hash, or None when the key is
    duplicated and no single line is its base (task 729). A run records
    these for the snapshot its prompt carried, so a later write checks
    what the run saw, not what the file holds by then."""
    seen: dict[str, str | None] = {}
    for entry in parse(text).entries:
        seen[entry.key] = line_hash(entry.text) if entry.key not in seen else None
    return tuple(seen.items())


def key_hash(key: str) -> str:
    """The store's name for a key: SHA-256 of the key, unsalted."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def split_lines(text: str) -> list[str]:
    parts = text.split("\n")
    lines = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def line_content(line: str) -> str:
    return line.rstrip("\n").rstrip("\r")


def line_ending(line: str) -> str:
    if line.endswith("\r\n"):
        return "\r\n"
    return "\n" if line.endswith("\n") else ""


def _entry(line: str, index: int, section: str | None) -> Entry | None:
    content = line_content(line)
    if not content.startswith("- ") or not content[2:].strip():
        return None
    tail = _TAIL.match(content)
    if (
        tail
        and len(tail.group("key")) <= MAX_KEY_CHARS
        and len(tail.group("text")) <= MAX_TEXT_CHARS
    ):
        try:
            day = date.fromisoformat(tail.group("date"))
        except ValueError:
            day = None
        if day is not None:
            return Entry(
                tail.group("key"),
                tail.group("text"),
                section,
                tail.group("source"),
                day,
                index,
                derived=False,
            )
    text = content[2:].strip()
    return Entry(derived_key(text), text, section, None, None, index, derived=True)


def parse(text: str) -> ParsedMemory:
    """Split ``text`` into lines and entries; nothing is rewritten."""
    lines = split_lines(text)
    entries: list[Entry] = []
    headings: list[tuple[str, int]] = []
    section: str | None = None
    loose_area = True  # before any ## heading, bullets are loose lines
    fence: str | None = None
    for index, line in enumerate(lines):
        content = line_content(line)
        marker = _FENCE.match(content)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is not None:
            continue
        if content.startswith("#"):
            name = content[3:] if content.startswith("## ") else None
            if name in SECTIONS:
                section = name
                headings.append((name, index))
            elif content.startswith("##"):
                section = None
            # A single-# title ends a section but keeps the loose area open
            # only while no ## heading has been seen.
            if content.startswith("##"):
                loose_area = False
            elif headings or not loose_area:
                section = None
            continue
        if section is not None or loose_area:
            entry = _entry(line, index, section)
            if entry is not None:
                entries.append(entry)
    return ParsedMemory(tuple(lines), tuple(entries), tuple(headings))


def render(parsed: ParsedMemory) -> str:
    """The file text back, byte for byte."""
    return "".join(parsed.lines)


def prompt_copy(text: str) -> str:
    """``text`` with each entry's tail shrunk to its key alone.

    Tail-less entries and loose lines show their derived key, so every
    addressable line names the key an op can target.
    """
    parsed = parse(text)
    lines = list(parsed.lines)
    for entry in parsed.entries:
        lines[entry.line] = f"- {entry.text} _{entry.key}_" + line_ending(lines[entry.line])
    return "".join(lines)


def entry_line(text: str, source: str, day: date, key: str) -> str:
    return f"- {text} _{source} · {day.isoformat()} · {key}_"


def insert_into_section(lines: list[str], section: str, content: str) -> list[str]:
    """``lines`` with ``content`` added to ``section``, heading created lazily."""
    parsed = parse("".join(lines))
    present = [name for name, _ in parsed.headings]
    if section in present:
        start = next(index for name, index in parsed.headings if name == section)
        end = next(
            (index for _, index in parsed.headings if index > start),
            len(lines),
        )
        # The section runs to the next heading line of any kind, outside fences.
        fence: str | None = None
        for index in range(start + 1, len(lines)):
            line_text = line_content(lines[index])
            marker = _FENCE.match(line_text)
            if marker:
                token = marker.group(1)
                if fence is None:
                    fence = token
                elif token[0] == fence[0] and len(token) >= len(fence):
                    fence = None
            elif fence is None and line_text.startswith("#"):
                end = index
                break
        at = start + 1
        for index in range(start + 1, end):
            if line_content(lines[index]).strip():
                at = index + 1
        return _splice(lines, at, [content])
    order = SECTIONS.index(section)
    later = [index for name, index in parsed.headings if SECTIONS.index(name) > order]
    block = [f"## {section}", content]
    if later:
        at = min(later)
        if at > 0 and line_content(lines[at - 1]).strip():
            block.insert(0, "")
        block.append("")
        return _splice(lines, at, block)
    if lines and line_content(lines[-1]).strip():
        block.insert(0, "")
    return _splice(lines, len(lines), block)


def _splice(lines: list[str], at: int, contents: list[str]) -> list[str]:
    """Insert whole lines at ``at``, keeping every other line as it was."""
    lines = list(lines)
    if at > 0 and not lines[at - 1].endswith("\n"):
        lines[at - 1] += "\n"
    block = [content + "\n" for content in contents]
    return lines[:at] + block + lines[at:]
