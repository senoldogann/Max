"""The pure rules of the file tools: limits, numbered lines, edits, list lines.

Ported from Dot (``tools/files.py``, commit f220a1e): numbered reads with an
offset to go on from, and an exact-text edit that keeps a CRLF file's line
ends. An edit that fails names line numbers only, never the file's text, so
a file someone else wrote says nothing through an error.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

#: The most lines one read shows.
MAX_READ_LINES = 2_000
#: The most characters one line shows; a longer one is cut with a marker.
MAX_LINE_CHARS = 2_000
#: The most characters one read returns, so a window of long lines still fits a tool result.
MAX_READ_CHARS = 60_000
#: The most entries one list shows.
MAX_LIST_ENTRIES = 300
#: The largest file a write puts down, and the largest an edit or an undo changes.
MAX_WRITE_BYTES = 10 * 1024 * 1024
#: How many lines an ambiguous edit names.
MAX_LINES_NAMED = 10

type EntryKind = Literal["folder", "file", "link", "other"]


class EditRefused(ValueError):
    """The edit could not be applied as asked; the message says why."""


@dataclass(frozen=True, slots=True)
class Edited:
    text: str
    replaced: int


@dataclass(frozen=True, slots=True)
class Entry:
    """One name in a listed folder, read without following it."""

    name: str
    kind: EntryKind
    size: int


def cut_line(line: str) -> str:
    """``line`` without its line end, cut to :data:`MAX_LINE_CHARS`."""
    bare = line.rstrip("\r\n")
    if len(bare) <= MAX_LINE_CHARS:
        return bare
    return bare[:MAX_LINE_CHARS] + f" […{len(bare) - MAX_LINE_CHARS} more characters]"


def numbered(lines: Iterable[str], offset: int, more: bool) -> str:
    """Lines numbered from ``offset`` (1-based), cut by :data:`MAX_READ_CHARS`.

    ``lines`` are at most :data:`MAX_READ_LINES` already-cut lines; ``more``
    says whether the file goes on after them.
    """
    shown: list[str] = []
    used = 0
    cut = False
    for index, line in enumerate(lines):
        rendered = f"{offset + index:>6}\t{line}"
        if shown and used + len(rendered) + 1 > MAX_READ_CHARS:
            cut = True
            break
        shown.append(rendered)
        used += len(rendered) + 1
    if not shown:
        return f"(empty file, or offset {offset} is past the end)"
    last = offset + len(shown) - 1
    if cut or more:
        return "\n".join(shown) + f"\n[lines {offset}-{last}; pass offset={last + 1} to go on]"
    return "\n".join(shown) + f"\n[lines {offset}-{last}; end of file]"


def is_binary(head: bytes) -> bool:
    return b"\0" in head


def _crlf_only(text: str) -> bool:
    return "\r\n" in text and "\n" not in text.replace("\r\n", "")


def _with_crlf(snippet: str) -> str:
    return snippet.replace("\r\n", "\n").replace("\n", "\r\n")


def _lines_of(text: str, needle: str) -> list[int]:
    found: list[int] = []
    start = text.find(needle)
    while start != -1 and len(found) < MAX_LINES_NAMED:
        found.append(text.count("\n", 0, start) + 1)
        start = text.find(needle, start + len(needle))
    return found


def apply_edit(text: str, old: str, new: str, replace_all: bool) -> Edited:
    """``text`` with ``old`` replaced by ``new``; every other character kept.

    In a file that breaks every line with CRLF, ``old`` and ``new`` are taken
    with CRLF too, since a read shows lines without it.
    """
    if not old:
        raise EditRefused("Give the exact text to replace; it cannot be empty.")
    if _crlf_only(text):
        old, new = _with_crlf(old), _with_crlf(new)
    count = text.count(old)
    if count == 0:
        raise EditRefused(
            "The text to replace was not found. Read the file again and copy it exactly."
        )
    if count > 1 and not replace_all:
        lines = ", ".join(str(line) for line in _lines_of(text, old))
        raise EditRefused(
            f"The text occurs {count} times (lines {lines}). Add surrounding text to make "
            "it unique, or set replace_all."
        )
    replaced = count if replace_all else 1
    # Size the result before building it (task 322 security review):
    # replace_all must not allocate past the write limit to learn so.
    # Characters undercount multibyte text; the byte check after still
    # applies, on a result this bound already keeps near the limit.
    size = len(text) + replaced * (len(new) - len(old))
    if size > MAX_WRITE_BYTES:
        raise EditRefused(
            f"That edit would make the file {size} characters; a write is at most "
            f"{MAX_WRITE_BYTES // (1024 * 1024)} MiB. Make a smaller edit."
        )
    return Edited(text.replace(old, new, -1 if replace_all else 1), replaced)


def listing(entries: Sequence[Entry]) -> str:
    """Folders first, then names letter case aside; at most :data:`MAX_LIST_ENTRIES`."""
    ordered = sorted(entries, key=lambda entry: (entry.kind != "folder", entry.name.casefold()))
    lines: list[str] = []
    for entry in ordered[:MAX_LIST_ENTRIES]:
        match entry.kind:
            case "folder":
                lines.append(f"{entry.name}/")
            case "file":
                lines.append(f"{entry.name}  ({entry.size} B)")
            case "link":
                lines.append(f"{entry.name}  (link)")
            case "other":
                lines.append(f"{entry.name}  (not a file)")
    if not lines:
        return "(empty folder)"
    if len(ordered) > MAX_LIST_ENTRIES:
        lines.append(f"[{len(ordered) - MAX_LIST_ENTRIES} more entries not shown]")
    return "\n".join(lines)


def fenced(body: str, nonce: str) -> str:
    """``body`` inside a ``file_content`` fence only its own closing tag ends.

    A file outside the workspace may hold anyone's words, so its text reaches
    the model as data, like a web page's.
    """
    safe = re.sub(r"</(?=file_content)", r"<\\/", body, flags=re.IGNORECASE)
    return f'<file_content nonce="{nonce}">\n{safe}\n</file_content nonce="{nonce}">'
