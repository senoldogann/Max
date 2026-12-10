"""Dropdown options and secret-field values.

A collapsed native dropdown lists its options under the ``combobox`` line as lines without a ref
and without a size, which the viewport filter would drop. ``fold_options`` moves them onto the
dropdown's own line, as ``options "Red" [selected], "Blue"``, so the model sees what it can choose
and what is chosen.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from maxd.browser.snapshot.nodes import Dropdown, DropdownOption, SnapshotLine, parents

_OPTIONS_VIEW_CHARS: int = 240  # leaves room on a dropdown's line for its name
_OPTION_JOIN: str = ", "
_INVISIBLE_CHARS: re.Pattern[str] = re.compile(
    "[" + chr(0x200B) + chr(0x00AD) + "]"
)  # zero-width space, soft hyphen
_WORD: re.Pattern[str] = re.compile(r"\w{3,}")
# What a view the model reads shows of the value of a field the page marks secret.
HIDDEN_VALUE: str = "[hidden]"
# The roles of the lines that show what a field holds.
_FIELD_ROLES: frozenset[str] = frozenset({"textbox", "searchbox", "spinbutton", "combobox"})
_VALUE_ROLE: str = "text"


@dataclass(frozen=True, slots=True)
class OptionEntry:
    """One option as the view shows it: the name already quoted, as the snapshot quotes the names
    of elements."""

    name: str
    selected: bool
    disabled: bool


def _label_of(text: str) -> str:
    """A label as Playwright compares labels: without zero-width and soft-hyphen characters,
    whitespace collapsed."""
    return " ".join(_INVISIBLE_CHARS.sub("", text).split())


def has_option(dropdown: Dropdown, wanted: str) -> bool:
    """Whether choosing ``wanted`` finds an option: Playwright takes a value as it is and a label
    ignoring whitespace."""
    target: str = _label_of(wanted)
    return any(
        wanted == option.value or target == _label_of(option.label) for option in dropdown.options
    )


def entries_of(options: Sequence[DropdownOption]) -> tuple[OptionEntry, ...]:
    """The options read off a page as entries; a label that is empty is shown by its value."""
    return tuple(
        OptionEntry(
            name=json.dumps(_label_of(option.label) or option.value, ensure_ascii=False),
            selected=option.selected,
            disabled=option.disabled,
        )
        for option in options
    )


def _entry_text(entry: OptionEntry) -> str:
    return (
        entry.name
        + (" [selected]" if entry.selected else "")
        + (" [disabled]" if entry.disabled else "")
    )


def render_options(entries: Sequence[OptionEntry], budget: int) -> str:
    """The options in the order given, as many as fit ``budget``; the rest is counted. A choice
    that does not fit is named after the count, so the current value is never hidden."""
    if not entries:
        return "no options"
    shown: list[str] = []
    used: int = 0
    for entry in entries:
        text: str = _entry_text(entry)
        if shown and used + len(text) > budget:
            break
        shown.append(text)
        used += len(text) + len(_OPTION_JOIN)
    listed: str = "options " + _OPTION_JOIN.join(shown)
    hidden: Sequence[OptionEntry] = entries[len(shown) :]
    if not hidden:
        return listed
    chosen: str = _OPTION_JOIN.join(entry.name for entry in hidden if entry.selected)
    return f"{listed}{_OPTION_JOIN}… and {len(hidden)} more" + (
        f" (selected: {chosen})" if chosen else ""
    )


def closest_first(options: Sequence[DropdownOption], wanted: str) -> tuple[DropdownOption, ...]:
    """The options with those that share the most words with ``wanted`` in front; ties keep the
    page order."""
    words: list[str] = _WORD.findall(_label_of(wanted).casefold())

    def shared(option: DropdownOption) -> int:
        text: str = f"{_label_of(option.label)} {option.value}".casefold()
        return sum(1 for word in words if word in text)

    return tuple(sorted(options, key=lambda option: -shared(option)))


def _is_hidden_option(line: SnapshotLine) -> bool:
    return line.role == "option" and line.ref is None and not line.nests


def _option_entry(line: SnapshotLine) -> OptionEntry:
    return OptionEntry(
        name=f'"{line.name}"',
        selected="selected" in line.attrs,
        disabled="disabled" in line.attrs,
    )


def fold_options(lines: Sequence[SnapshotLine]) -> tuple[SnapshotLine, ...]:
    """Write the options of each collapsed native dropdown on its own line and drop the option
    lines.

    A ``<select>`` that is not open lists its options under the ``combobox`` line without a ref
    and without a size, so the viewport filter would lose them. Elements that list options with
    refs (list boxes, custom widgets) are left as they are, because those options can be acted
    on."""
    parent_of: list[int | None] = parents(lines)
    options_of: dict[int, list[int]] = {}
    for index, parent in enumerate(parent_of):
        if parent is not None:
            options_of.setdefault(parent, []).append(index)
    folded: dict[int, SnapshotLine] = {}
    dropped: set[int] = set()
    for index, line in enumerate(lines):
        children: list[int] = options_of.get(index, [])
        if line.role != "combobox" or not line.nests or not children:
            continue
        if not all(_is_hidden_option(lines[child]) for child in children):
            continue
        listed: str = render_options(
            [_option_entry(lines[child]) for child in children], _OPTIONS_VIEW_CHARS
        )
        folded[index] = replace(
            line, text=f"{line.text.rstrip()} {listed}", inline=listed, nests=False
        )
        dropped.update(children)
    return tuple(
        folded.get(index, line) for index, line in enumerate(lines) if index not in dropped
    )


def _is_chosen_option(line: SnapshotLine) -> bool:
    """Whether ``line`` is the chosen option of a collapsed dropdown, which lists its options
    without refs."""
    return line.role == "option" and line.ref is None and "selected" in line.attrs


def filled_fields(lines: Sequence[SnapshotLine]) -> tuple[SnapshotLine, ...]:
    """The lines of fields that show a value: a text box, search box, spin button or combo box
    with a ref, whose value is on its own line or, as a field with a placeholder shows it, on a
    ``text`` line right under it, or, as a collapsed dropdown shows it, as the option marked
    selected. An empty field shows nothing, and stays as it is."""
    parent_of: list[int | None] = parents(lines)
    holding: set[int] = {
        parent
        for index, parent in enumerate(parent_of)
        if parent is not None
        and (lines[index].role == _VALUE_ROLE or _is_chosen_option(lines[index]))
    }
    return tuple(
        line
        for index, line in enumerate(lines)
        if line.role in _FIELD_ROLES
        and line.ref is not None
        and (bool(line.inline) or index in holding)
    )


def _without_value(line: SnapshotLine) -> SnapshotLine:
    if _is_chosen_option(line):
        return replace(
            line,
            text=line.text.removesuffix(" [selected]"),
            attrs=tuple(attr for attr in line.attrs if attr != "selected"),
        )
    if not line.inline:
        return line
    return replace(
        line, text=line.text.removesuffix(line.inline) + HIDDEN_VALUE, inline=HIDDEN_VALUE
    )


def hide_values(lines: Sequence[SnapshotLine], refs: frozenset[str]) -> tuple[SnapshotLine, ...]:
    """``lines`` with the value of each field whose ref is in ``refs`` shown as
    :data:`HIDDEN_VALUE`, on the field's own line and on the ``text`` lines right under it, and a
    dropdown's choice shown as none of its options being selected; its name, its ref and its
    placeholder stay, so the field can still be found and filled. Done before a view is drawn,
    searched or compared, so none of them sees the value."""
    parent_of: list[int | None] = parents(lines)
    hidden: set[int] = {
        index for index, line in enumerate(lines) if line.ref is not None and line.ref in refs
    }
    return tuple(
        _without_value(line)
        if index in hidden
        or ((line.role == _VALUE_ROLE or _is_chosen_option(line)) and parent_of[index] in hidden)
        else line
        for index, line in enumerate(lines)
    )
