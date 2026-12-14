"""Git merge driver for Xcode string catalogs (`.xcstrings`).

Two branches that each add strings to the same catalog conflict in git's line
merge even though the result is just the union of their keys. This driver
merges the catalog as JSON instead: per string key, a three-way choice between
the common ancestor and the two sides. A key both sides changed differently is
a real conflict: the driver leaves our side in place, names the keys, and exits
1 so git reports the file as conflicted.

Git calls it as ``merge_xcstrings.py %O %A %B`` (ancestor, ours, theirs) and
reads the result from ``%A``. Stdlib only and Python 3.9 compatible, because
git runs it with the system ``python3`` (3.9 on macOS). Register it once per
clone with ``engine/scripts/setup_merge_drivers.sh``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, TypeVar

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import TypeAlias

    Json: TypeAlias = "bool | int | float | str | list[Json] | dict[str, Json] | None"  # noqa: UP040  # 3.9
    Catalog: TypeAlias = "dict[str, Json]"  # noqa: UP040  # a type statement fails on 3.9

# A PEP 695 type parameter would not parse on Python 3.9, which runs this driver.
_T = TypeVar("_T")


class MergeResult(NamedTuple):
    """The merged catalog text and the keys both sides changed differently."""

    text: str
    conflicts: tuple[str, ...]


class DuplicateKeyError(ValueError):
    """A JSON object names one key twice with different values."""


class _Absent:
    """A key one side does not have."""


_ABSENT = _Absent()


def _unique_pairs(pairs: list[tuple[str, Json]]) -> dict[str, Json]:
    """An object hook that keeps one copy of an identical duplicate and refuses a differing one."""
    result: dict[str, Json] = {}
    for key, value in pairs:
        if key in result and result[key] != value:
            raise DuplicateKeyError(f"key {key!r} appears twice with different values")
        result[key] = value
    return result


def parse_catalog(text: str) -> Catalog:
    """The catalog as a dict; identical duplicate keys collapse to one."""
    parsed: Json = json.loads(text, object_pairs_hook=_unique_pairs)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("strings"), dict):
        raise ValueError("not a string catalog: no top-level 'strings' object")
    return parsed


def render_catalog(catalog: Catalog, separator: str) -> str:
    """The catalog in Xcode's layout: two-space indent and the given key separator."""
    return json.dumps(catalog, indent=2, ensure_ascii=False, separators=(",", separator)) + "\n"


def key_separator(text: str) -> str:
    """The key separator a catalog file uses: Xcode writes ``" : "``, some files ``": "``."""
    return " : " if '" : ' in text else ": "


def _choose(base: _T, ours: _T, theirs: _T) -> tuple[_T, bool]:  # noqa: UP047  # see _T
    """The three-way choice for one value, and whether it is a conflict (ours kept)."""
    if ours == theirs or base == theirs:
        return ours, False
    if base == ours:
        return theirs, False
    return ours, True


def _merged_order(ours: Sequence[str], theirs: Sequence[str], keep: set[str]) -> list[str]:
    """Our key order, with each key only theirs has placed after its predecessor in theirs."""
    order = [key for key in ours if key in keep]
    placed = set(order)
    for index, key in enumerate(theirs):
        if key in placed or key not in keep:
            continue
        before = next((k for k in reversed(theirs[:index]) if k in placed), None)
        order.insert(order.index(before) + 1 if before is not None else 0, key)
        placed.add(key)
    return order


def _get(strings: dict[str, Json], key: str) -> Json | _Absent:
    return strings.get(key, _ABSENT)


def _merge_strings(
    base: dict[str, Json], ours: dict[str, Json], theirs: dict[str, Json]
) -> tuple[dict[str, Json], tuple[str, ...]]:
    """The merged ``strings`` object and the conflicting keys."""
    merged: dict[str, Json] = {}
    conflicts: list[str] = []
    for key in {*base, *ours, *theirs}:
        chosen, conflict = _choose(_get(base, key), _get(ours, key), _get(theirs, key))
        if conflict:
            conflicts.append(key)
        if not isinstance(chosen, _Absent):
            merged[key] = chosen
    order = _merged_order(list(ours), list(theirs), set(merged))
    return {key: merged[key] for key in order}, tuple(sorted(conflicts))


def _strings(catalog: Catalog) -> dict[str, Json]:
    strings = catalog["strings"]
    if not isinstance(strings, dict):
        raise ValueError("'strings' is not an object")
    return strings


def merge_catalogs(base_text: str, ours_text: str, theirs_text: str) -> MergeResult:
    """The three-way merge of three catalog texts, laid out like ours."""
    base, ours, theirs = (parse_catalog(t) for t in (base_text, ours_text, theirs_text))
    conflicts: list[str] = []
    merged: Catalog = {}
    fields = [key for key in ours if key != "strings"]
    fields += [key for key in theirs if key not in ours and key != "strings"]
    for field in fields:
        value, conflict = _choose(base.get(field), ours.get(field), theirs.get(field))
        if conflict:
            conflicts.append(field)
        merged[field] = value
    strings, string_conflicts = _merge_strings(_strings(base), _strings(ours), _strings(theirs))
    merged["strings"] = strings
    ordered = {key: merged[key] for key in sorted(merged)}
    text = render_catalog(ordered, key_separator(ours_text))
    return MergeResult(text, tuple(conflicts) + string_conflicts)


def main(argv: Sequence[str]) -> int:
    """Merge ``%O %A %B`` into ``%A``; 0 when clean, 1 when keys conflict."""
    base_path, ours_path, theirs_path = (Path(arg) for arg in argv)
    texts = [path.read_text(encoding="utf-8") for path in (base_path, ours_path, theirs_path)]
    result = merge_catalogs(*texts)
    if result.conflicts:
        keys = ", ".join(result.conflicts)
        print(f"xcstrings merge: {ours_path} has keys both sides changed: {keys}", file=sys.stderr)
        return 1
    ours_path.write_text(result.text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
