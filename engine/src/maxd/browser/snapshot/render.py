"""Rendering lines for the model: wrapper strip, diffing, the character budget, search, links.

The rendered view keeps what the model can act on or read and leaves out scaffolding: anonymous
layout wrappers (``generic``, ``table``, ``cell`` ...), separator text such as ``|`` and link
targets, which ``link_lines`` serves on demand.
"""

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from urllib.parse import urljoin

from maxd.browser.snapshot.nodes import (
    SnapshotLine,
    ViewDiff,
    fed_lines,
    parents,
    ref_of,
    shape_of,
)
from maxd.vault.redaction import clip

# The character budget of a rendered view.
VIEW_BUDGET_CHARS: int = 9_000

_MAX_LINE_CHARS: int = 400
_MAX_LINK_CHARS: int = 300
_CONTEXT_HOPS: int = 6
_NAMED: re.Pattern[str] = re.compile(r'^\s*- (?!generic\b)([A-Za-z][\w-]*) "((?:[^"\\]|\\.)*)"')
# Roles that only lay out other elements; without a name or text of their own they are not shown.
_TRANSPARENT_ROLES: frozenset[str] = frozenset(
    {"generic", "table", "rowgroup", "cell", "group", "list"}
)
# Roles that group related elements (a table row, a list item); shown only when something inside
# them is shown.
_GROUPING_ROLES: frozenset[str] = frozenset({"row", "listitem"})
_SEPARATOR_CHARS: frozenset[str] = frozenset("|()[]{}<>/\\·•–—-,.:;*~»«›‹…&\"'")  # noqa: RUF001 typographic separators are matched on purpose
_URL_ROLE: str = "/url"
_HIDDEN_SCHEMES: tuple[str, ...] = ("javascript:", "data:")


@dataclass(frozen=True, slots=True)
class _Layout:
    shown: tuple[bool, ...]  # whether the line appears in the rendered view
    indent: tuple[int, ...]  # nesting level among the shown lines
    has_children: tuple[bool, ...]  # whether a shown line has shown children


def _is_separator_text(line: SnapshotLine) -> bool:
    content: str = (line.inline or "").strip()
    return all(char in _SEPARATOR_CHARS or char.isspace() for char in content)


def _hidden_by_itself(line: SnapshotLine) -> bool:
    """Lines that never reach the model: link targets, separator text and anonymous layout
    wrappers."""
    if line.role == _URL_ROLE:
        return True
    if line.role == "text":
        return _is_separator_text(line)
    if line.role in _TRANSPARENT_ROLES and line.inline is None:
        return not line.name or (line.role == "generic" and line.nests)
    return False


def _layout(lines: Sequence[SnapshotLine]) -> _Layout:
    parent_of: list[int | None] = parents(lines)
    shown: list[bool] = [not _hidden_by_itself(line) for line in lines]
    has_content: list[bool] = [False] * len(lines)
    for index in range(len(lines) - 1, -1, -1):  # children before parents
        line: SnapshotLine = lines[index]
        if shown[index] and line.role in _GROUPING_ROLES and not line.name and line.inline is None:
            shown[index] = has_content[index]
        parent: int | None = parent_of[index]
        if parent is not None and (shown[index] or has_content[index]):
            has_content[parent] = True
    nearest_shown: list[int | None] = []
    indent: list[int] = []
    for index in range(len(lines)):
        parent = parent_of[index]
        ancestor: int | None = (
            None if parent is None else (parent if shown[parent] else nearest_shown[parent])
        )
        nearest_shown.append(ancestor)
        indent.append(0 if ancestor is None else indent[ancestor] + 1)
    has_children: list[bool] = [False] * len(lines)
    for index in range(len(lines)):
        ancestor = nearest_shown[index]
        if shown[index] and ancestor is not None:
            has_children[ancestor] = True
    return _Layout(shown=tuple(shown), indent=tuple(indent), has_children=tuple(has_children))


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_LINE_CHARS else f"{text[: _MAX_LINE_CHARS - 1]}…"


def _without_open_colon(line: SnapshotLine, opens_block: bool) -> str:
    text: str = line.text.strip()
    return text[:-1] if line.nests and not opens_block and text.endswith(":") else text


def render_lines(lines: Sequence[SnapshotLine]) -> str:
    """Render lines for the model: scaffolding disappears and the remaining elements move up to
    fill the gap."""
    layout: _Layout = _layout(lines)
    rendered: list[str] = []
    for index, line in enumerate(lines):
        if layout.shown[index]:
            text: str = _without_open_colon(line, layout.has_children[index])
            rendered.append("  " * layout.indent[index] + _clip(text))
    return "\n".join(rendered)


def count_refs(lines: Sequence[SnapshotLine]) -> int:
    layout: _Layout = _layout(lines)
    return sum(
        1 for index, line in enumerate(lines) if line.ref is not None and layout.shown[index]
    )


def _refs_in(line: str) -> list[str]:
    item: str = line.strip()
    if not item.startswith("- "):
        return []
    ref: str | None = ref_of(item, shape_of(item))
    return [] if ref is None else [ref]


def diff_views(previous: str, current: str) -> ViewDiff:
    """Line-level multiset diff of two rendered views. Refs stay stable while an element's role
    and name do not."""
    before: Counter[str] = Counter(line.strip() for line in fed_lines(previous))
    budget: Counter[str] = Counter(before)
    added: list[str] = []
    current_lines: list[str] = fed_lines(current)
    for line in current_lines:
        key: str = line.strip()
        if budget[key] > 0:
            budget[key] -= 1
        else:
            added.append(line)
    after: Counter[str] = Counter(line.strip() for line in current_lines)
    present: set[str] = {ref for line in after for ref in _refs_in(line)}
    gone: set[str] = {ref for line in (before - after) for ref in _refs_in(line)} - present
    return ViewDiff(
        added=tuple(added),
        removed_refs=tuple(sorted(gone)),
        unchanged=len(current_lines) - len(added),
    )


def render_diff(diff: ViewDiff) -> str:
    """The delta as the model reads it: a header with the counts (one plain line when nothing
    changed, so an act on a page that stayed the same costs the model one line, not the page
    again) and the new or changed lines."""
    if not diff.added and not diff.removed_refs:
        header: str = (
            f"# no change since the last observation ({diff.unchanged} lines unchanged); "
            "the refs still hold"
        )
    else:
        header = (
            f"# changed since the last observation: {len(diff.added)} new/changed lines, "
            f"{diff.unchanged} unchanged"
        )
    if diff.removed_refs:
        header += f"; removed refs: {', '.join(diff.removed_refs[:20])}"
    return "\n".join((header, *diff.added))


def prefer_diff(diff: ViewDiff, current: str) -> bool:
    """A diff is only worth showing when it is clearly smaller than the whole view."""
    added_chars: int = sum(len(line) for line in diff.added)
    return diff.unchanged > 0 and added_chars * 2 < len(current) and len(diff.added) <= 60


def fit_to_budget(text: str, max_chars: int) -> tuple[str, int]:
    """Cut ``text`` at a line boundary so it fits ``max_chars``; returns the text and how many
    lines were dropped."""
    if len(text) <= max_chars:
        return text, 0
    lines: list[str] = fed_lines(text)
    used: int = 0
    kept: list[str] = []
    for line in lines:
        if used + len(line) + 1 > max_chars:
            break
        kept.append(line)
        used += len(line) + 1
    return "\n".join(kept), len(lines) - len(kept)


def _context_label(
    lines: Sequence[SnapshotLine], parent_of: Sequence[int | None], index: int
) -> str | None:
    """The role and name of the nearest named ancestor, so identical buttons can be told apart."""
    ancestor: int | None = parent_of[index]
    for _ in range(_CONTEXT_HOPS):
        if ancestor is None:
            return None
        named: re.Match[str] | None = _NAMED.match(lines[ancestor].text)
        if named is not None:
            return f'{named.group(1)} "{named.group(2)[:60]}"'
        ancestor = parent_of[ancestor]
    return None


def find_lines(lines: Sequence[SnapshotLine], needle: str, limit: int) -> tuple[str, ...]:
    """Shown lines with a ref that contain ``needle`` (any case), each followed by the context it
    sits in."""
    lowered: str = needle.lower()
    parent_of: list[int | None] = parents(lines)
    layout: _Layout = _layout(lines)
    hits: list[str] = []
    for index, line in enumerate(lines):
        if line.ref is None or not layout.shown[index] or lowered not in line.text.lower():
            continue
        label: str | None = _context_label(lines, parent_of, index)
        suffix: str = f"   (in {label})" if label is not None else ""
        hits.append(_clip(_without_open_colon(line, False)) + suffix)
        if len(hits) >= limit:
            break
    return tuple(hits)


def link_targets(lines: Sequence[SnapshotLine]) -> dict[int, str | None]:
    """The ``/url`` property of each link, by the link's index: the first of its direct children
    that has one, found in one pass over the lines."""
    parent_of: list[int | None] = parents(lines)
    targets: dict[int, str | None] = {}
    for index, line in enumerate(lines):
        parent: int | None = parent_of[index]
        if (
            parent is None
            or line.role != _URL_ROLE
            or line.depth != lines[parent].depth + 1
            or parent in targets
        ):
            continue
        if lines[parent].role == "link":
            targets[parent] = line.inline
    return targets


def link_lines(
    lines: Sequence[SnapshotLine],
    base_url: str,
    needle: str,
    limit: int,
    redact: Callable[[str], str],
) -> tuple[str, ...]:
    """Links of the whole page as ``ref  text -> absolute URL``; ``needle`` filters on text and
    URL (any case).

    The joined URL is passed through ``redact`` whole before it is cut or
    searched: a relative link takes the page's own address, which the
    snapshot's redaction never saw (recheck of PR #565).
    """
    lowered: str = needle.lower()
    hits: list[str] = []
    targets: dict[int, str | None] = link_targets(lines)
    for index, line in enumerate(lines):
        if line.role != "link" or line.ref is None:
            continue
        href: str | None = targets.get(index)
        if href is None or href.lower().startswith(_HIDDEN_SCHEMES):
            continue
        target: str = redact(urljoin(base_url, href))
        shown_target: str = clip(target, _MAX_LINK_CHARS, str)
        label: str = " ".join(line.name.split()) or "(no text)"
        if lowered in f"{label} {target}".lower():
            hits.append(f"{line.ref}  {label} -> {shown_target}")
            if len(hits) >= limit:
                break
    return tuple(hits)
