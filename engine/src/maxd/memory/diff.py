"""What a whole-file memory write changes, line by line; pure, for the approval card.

The comparison is bounded: lines both versions share at the start and the
end are skipped first, and when the rest is still too large to compare
cheaply (``SequenceMatcher`` grows much faster than linearly on repeated
lines) only the line counts are reported. Callers run it off the event loop.
"""

from dataclasses import dataclass
from difflib import SequenceMatcher

#: Above this many differing lines on either side, only counts are reported.
MAX_COMPARED_LINES = 200
#: Above this many UTF-8 bytes on either side, only counts are reported.
MAX_COMPARED_BYTES = 64 * 1024


@dataclass(frozen=True, slots=True)
class LineChange:
    """The nonblank lines a rewrite adds and removes, in file order."""

    added: tuple[str, ...]
    removed: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LineCounts:
    """A rewrite too large to compare: only how many lines each version has."""

    before: int
    after: int


def _shared_ends(old: list[str], new: list[str]) -> tuple[int, int]:
    """How many lines the two versions share at the start and, after that, at the end."""
    limit = min(len(old), len(new))
    start = 0
    while start < limit and old[start] == new[start]:
        start += 1
    end = 0
    while end < limit - start and old[-1 - end] == new[-1 - end]:
        end += 1
    return start, end


def line_change(before: str, after: str) -> LineChange | LineCounts:
    """Compare two versions of a file by line; blank lines do not count."""
    old = before.splitlines()
    new = after.splitlines()
    too_big = max(len(before.encode("utf-8")), len(after.encode("utf-8"))) > MAX_COMPARED_BYTES
    start, end = _shared_ends(old, new)
    old_middle = old[start : len(old) - end]
    new_middle = new[start : len(new) - end]
    if too_big or max(len(old_middle), len(new_middle)) > MAX_COMPARED_LINES:
        return LineCounts(len(old), len(new))
    added: list[str] = []
    removed: list[str] = []
    matcher = SequenceMatcher(None, old_middle, new_middle, autojunk=False)
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            removed.extend(line for line in old_middle[old_start:old_end] if line.strip())
        if tag in ("replace", "insert"):
            added.extend(line for line in new_middle[new_start:new_end] if line.strip())
    return LineChange(tuple(added), tuple(removed))


def _lines(count: int) -> str:
    return f"{count} line" if count == 1 else f"{count} lines"


def change_counts(change: LineChange | LineCounts) -> str:
    """A short count of the change, such as ``+2 lines, -1 line``."""
    if isinstance(change, LineCounts):
        return f"{_lines(change.before)} replaced by {_lines(change.after)}, too large to compare"
    if not change.added and not change.removed:
        return "No text changes"
    return f"+{_lines(len(change.added))}, -{_lines(len(change.removed))}"
