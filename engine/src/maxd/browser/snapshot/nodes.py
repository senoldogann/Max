"""Snapshot lines: parsing Playwright's aria snapshot (mode ``ai``, with boxes) into typed nodes.

A snapshot line looks like ``- button "Save" [ref=e12] [box=10,20,80,32]``. The box is in CSS
pixels relative to the viewport of the frame that owns the element, which is why content of an
iframe is compared with the iframe element's size and not with the page viewport.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

_INDENT: re.Pattern[str] = re.compile(r"^( *)- ")
_BOX: re.Pattern[str] = re.compile(r" \[box=(-?[\d.]+),(-?[\d.]+),([\d.]+),([\d.]+)\]")
_REF: re.Pattern[str] = re.compile(r"\[ref=([^\]]+)\]")
_COSMETIC: re.Pattern[str] = re.compile(r" \[cursor=pointer\]")
_ATTRIBUTE: re.Pattern[str] = re.compile(r"\[([^\]]*)\]")
_QUOTED_KEY: re.Pattern[str] = re.compile(r"^(?P<lead>\s*- )'(?P<key>(?:[^']|'')*)'(?P<tail>:.*)?$")
_SHAPE: re.Pattern[str] = re.compile(
    r'^\s*- (?P<role>/?[\w-]+)(?: "(?P<name>(?:[^"\\]|\\.)*)")?(?P<attrs>(?: \[[^\]]*\])*)'
    r"(?P<tail>:(?: (?P<inline>.*))?)?$"
)


@dataclass(frozen=True, slots=True)
class Box:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True, slots=True)
class SnapshotLine:
    depth: int
    text: str  # the original line without its [box=...] and [cursor=...] suffixes
    ref: str | None
    box: Box | None
    role: str  # empty when the line has no recognisable shape
    name: str  # accessible name as written in the line, empty when there is none
    inline: str | None  # the text after the colon when a single text child is shown inline
    nests: bool  # children follow on deeper lines
    attrs: tuple[str, ...]  # bracketed properties other than the box: ref=e12, selected, disabled


@dataclass(frozen=True, slots=True)
class ViewDiff:
    added: tuple[str, ...]
    removed_refs: tuple[str, ...]
    unchanged: int


@dataclass(frozen=True, slots=True)
class DropdownOption:
    """One option of a native dropdown; the texts come from the page."""

    label: str
    value: str
    selected: bool
    disabled: bool


@dataclass(frozen=True, slots=True)
class Dropdown:
    """The options of a native ``<select>`` element in page order; they come from the page."""

    options: tuple[DropdownOption, ...]


def plain_key(text: str) -> str:
    """The line with its YAML-quoted key written out: Playwright quotes a whole key when the name
    contains ``: ``."""
    quoted: re.Match[str] | None = _QUOTED_KEY.match(text)
    if quoted is None:
        return text
    return f"{quoted.group('lead')}{quoted.group('key').replace(chr(39) * 2, chr(39))}" + (
        quoted.group("tail") or ""
    )


def shape_of(text: str) -> re.Match[str] | None:
    """The role/name/attrs shape of a snapshot line, or ``None`` when it has no known shape."""
    return _SHAPE.match(plain_key(text))


def ref_of(text: str, shape: re.Match[str] | None) -> str | None:
    """The ref of a line: one of the properties after its name, as a page can write ``[ref=...]``
    into a name to pass one control for another; in a line of no known shape, its last one."""
    if shape is not None:
        refs: list[str] = _REF.findall(shape.group("attrs"))
    else:
        refs = _REF.findall(text)
    return refs[-1] if refs else None


def _make_line(raw: str, depth: int) -> SnapshotLine:
    box_match: re.Match[str] | None = _BOX.search(raw)
    box: Box | None = None
    if box_match is not None:
        x, y, width, height = (float(group) for group in box_match.groups())
        box = Box(x=x, y=y, width=width, height=height)
    text: str = _COSMETIC.sub("", _BOX.sub("", raw))
    shape: re.Match[str] | None = shape_of(text)
    return SnapshotLine(
        depth=depth,
        text=text,
        ref=ref_of(text, shape),
        box=box,
        role=shape.group("role") if shape is not None else "",
        name=(shape.group("name") or "") if shape is not None else "",
        inline=shape.group("inline") if shape is not None else None,
        nests=shape is not None and shape.group("tail") == ":",
        attrs=tuple(_ATTRIBUTE.findall(shape.group("attrs"))) if shape is not None else (),
    )


def fed_lines(text: str) -> list[str]:
    """The lines of ``text`` as a line feed ends them, and nothing else: ``str.splitlines`` also
    ends a line at U+0085, U+2028, U+2029 and some control characters, which a page can put in an
    element's name."""
    return text.removesuffix("\n").split("\n") if text else []


def parse_snapshot(snapshot: str) -> tuple[SnapshotLine, ...]:
    """Split a snapshot into lines with their depth, ref, box and shape; lines that are not list
    items are dropped.

    Playwright ends a line with a line feed and writes an element's name as it is, so a name may
    hold U+0085, U+2028 or another character ``str.splitlines`` also breaks at: a page that put one
    in a name forged a line of its own, with a control's ref, ahead of the control's real line, so
    only a line feed ends one here (:func:`fed_lines`)."""
    lines: list[SnapshotLine] = []
    for raw in fed_lines(snapshot):
        indent: re.Match[str] | None = _INDENT.match(raw)
        if indent is not None:
            lines.append(_make_line(raw, len(indent.group(1)) // 2))
    return tuple(lines)


def parents(lines: Sequence[SnapshotLine]) -> list[int | None]:
    """Index of each line's parent (the nearest earlier line with a smaller depth), in one pass."""
    stack: list[int] = []
    result: list[int | None] = []
    for index, line in enumerate(lines):
        while stack and lines[stack[-1]].depth >= line.depth:
            stack.pop()
        result.append(stack[-1] if stack else None)
        stack.append(index)
    return result


def parent_indexes(lines: Sequence[SnapshotLine]) -> tuple[int | None, ...]:
    """Index of each line's parent in ``lines``, ``None`` for a line at the top."""
    return tuple(parents(lines))


def frame_owners(
    lines: Sequence[SnapshotLine], parent_of: Sequence[int | None]
) -> list[int | None]:
    """Index of the nearest ancestor that is an iframe element, whose viewport the line's box is
    relative to."""
    owners: list[int | None] = []
    for index in range(len(lines)):
        parent: int | None = parent_of[index]
        if parent is None:
            owners.append(None)
        elif lines[parent].role == "iframe":
            owners.append(parent)
        else:
            owners.append(owners[parent])
    return owners


def intersects(box: Box, width: float, height: float, margin: float) -> bool:
    return (
        box.x < width
        and box.x + box.width > 0
        and box.y < height + margin
        and box.y + box.height > -margin
    )


def line_for_ref(lines: Sequence[SnapshotLine], ref: str) -> str | None:
    for line in lines:
        if line.ref == ref:
            return line.text.strip()
    return None
