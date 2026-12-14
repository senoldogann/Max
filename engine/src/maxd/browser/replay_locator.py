"""Stable targets for browser replay, based on the recorded accessibility tree."""

import hashlib
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from maxd.browser.snapshot.nodes import SnapshotLine, parent_indexes, parse_snapshot

_WRAPPERS = frozenset({"generic", "none", "presentation", "group", "paragraph"})
_MAX_PART = 200
_MAX_DEPTH = 8
_MAX_SNAPSHOT = 120_000
_MAIN_REF = re.compile(r"e[0-9]+")


@dataclass(frozen=True, slots=True)
class Locator:
    """An unambiguous element, without a ref from any particular page load."""

    role: str
    name: str
    ancestors: tuple[tuple[str, str], ...]


def locator_key(target: Locator) -> str:
    """Compare the complete shape without persisting private page labels verbatim."""
    shape = repr((target.role, target.name, target.ancestors))
    return hashlib.sha256(shape.encode()).hexdigest()


def _part(line: SnapshotLine) -> tuple[str, str]:
    return line.role, " ".join(line.name.split())


def _ancestors(
    lines: Sequence[SnapshotLine], parents: Sequence[int | None], index: int
) -> tuple[tuple[str, str], ...] | None:
    result: list[tuple[str, str]] = []
    parent = parents[index]
    while parent is not None:
        role, name = _part(lines[parent])
        if role == "iframe" or not role or len(name) > _MAX_PART or len(role) > _MAX_PART:
            return None
        if name or role not in _WRAPPERS:
            result.append((role, name))
            if len(result) > _MAX_DEPTH:
                return None
        parent = parents[parent]
    return tuple(reversed(result))


def _candidates(snapshot: str) -> list[tuple[str, Locator]]:
    if len(snapshot) > _MAX_SNAPSHOT:
        return []
    lines = parse_snapshot(snapshot)
    parents = parent_indexes(lines)
    refs = Counter(line.ref for line in lines if line.ref is not None)
    if any(count != 1 for count in refs.values()):
        return []
    matches: list[tuple[str, Locator]] = []
    for index, line in enumerate(lines):
        role, name = _part(line)
        if line.ref is None or _MAIN_REF.fullmatch(line.ref) is None or not role or not name:
            continue
        if len(name) > _MAX_PART or len(role) > _MAX_PART:
            continue
        path = _ancestors(lines, parents, index)
        if path is not None:
            matches.append((line.ref, Locator(role, name, path)))
    return matches


def locator_index(snapshot: str) -> dict[str, Locator]:
    """The unique complete targets in an observation, without raw page text."""
    candidates = _candidates(snapshot)
    counts = Counter(locator for _, locator in candidates)
    return {ref: locator for ref, locator in candidates if counts[locator] == 1}


def locator_at(snapshot: str, ref: str) -> Locator | None:
    """Record a ref only when the target is uniquely recognizable."""
    return locator_index(snapshot).get(ref)


def resolve_locator(snapshot: str, locator: Locator) -> str | None:
    """Find precisely one fresh ref, never by ordinal or a fuzzy fallback."""
    return next((ref for ref, target in locator_index(snapshot).items() if target == locator), None)
