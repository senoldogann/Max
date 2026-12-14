"""Private issuance scope metadata from the bounded pre-prune AX tree walk."""

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import blake2b
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from maxd.desktop.view.nodes import AxNode

CONTAINER_ROLES: frozenset[str] = frozenset(
    {"AXList", "AXTable", "AXOutline", "AXGrid", "AXBrowser", "AXScrollArea"}
)


@dataclass(frozen=True, slots=True)
class ScopeStamp:
    parent: int | None
    content: bytes
    complete: bool


@dataclass(frozen=True, slots=True)
class ScopeIndex:
    # Missing ref means unknown. None specifically means outside a container.
    by_ref: Mapping[int, int | None]
    stamps: Mapping[int, ScopeStamp]


class ScopeSurvey:
    """Collect only fingerprints and ancestry, never raw values or native handles."""

    def __init__(self) -> None:
        self._hashes: dict[int, blake2b] = {}
        self._parents: dict[int, int | None] = {}
        self._incomplete: set[int] = set()
        self._by_ref: dict[int, int | None] = {}

    def observe(
        self, node: "AxNode", parent: int | None, scope: int | None, label: str, value: str | bytes
    ) -> int | None:
        if scope is None and node.role not in CONTAINER_ROLES:
            return None
        # repr of a typed tuple delimits fields, including multiline and Unicode names.
        stamp = repr(
            (node.key, parent, node.role, node.subrole, label, value, node.enabled, node.actions)
        ).encode("utf-8", errors="backslashreplace")
        if scope is not None:
            self._hashes[scope].update(stamp)
        if node.role in CONTAINER_ROLES:
            self._parents[node.key] = scope
            self._hashes[node.key] = blake2b(stamp, digest_size=16)
            return node.key
        return scope

    def observe_ref(self, ref: int, scope: int | None) -> None:
        self._by_ref[ref] = scope

    def incomplete(self, scope: int | None) -> None:
        if scope is not None:
            self._incomplete.add(scope)

    def finish(self) -> ScopeIndex:
        return ScopeIndex(
            MappingProxyType(self._by_ref),
            MappingProxyType(
                {
                    key: ScopeStamp(
                        self._parents[key], digest.digest(), key not in self._incomplete
                    )
                    for key, digest in self._hashes.items()
                }
            ),
        )


@dataclass(frozen=True, slots=True)
class ScopeChanges:
    own: frozenset[int]
    with_ancestors: frozenset[int]


def changed_scopes(before: ScopeIndex, after: ScopeIndex) -> ScopeChanges:
    """Collect dirty scopes and both ancestor chains of moved or removed scopes."""
    own = frozenset(
        key
        for key in before.stamps.keys() | after.stamps.keys()
        if before.stamps.get(key) != after.stamps.get(key)
        or not before.stamps[key].complete
        or not after.stamps[key].complete
    )
    pending = list(own)
    dirty: set[int] = set()
    while pending:
        key = pending.pop()
        if key in dirty:
            continue
        dirty.add(key)
        for stamps in (before.stamps, after.stamps):
            entry = stamps.get(key)
            if entry is not None and entry.parent is not None:
                pending.append(entry.parent)
    return ScopeChanges(own, frozenset(dirty))


def can_carry(ref: int, before: ScopeIndex, after: ScopeIndex, changes: ScopeChanges) -> bool:
    if ref not in before.by_ref or ref not in after.by_ref:
        return False
    scope = after.by_ref[ref]
    if before.by_ref[ref] != scope:
        return False
    if scope is not None and scope in changes.with_ancestors:
        return False
    # Propagated dirtiness affects refs in that scope itself, not clean siblings.
    # An ancestor's own change, however, can change what its nested controls act on.
    while scope is not None:
        stamp = after.stamps.get(scope)
        if stamp is None or scope not in before.stamps or scope in changes.own:
            return False
        scope = stamp.parent
    return True
