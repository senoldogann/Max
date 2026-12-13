"""Whether the approval card shows a stored text, or a memory change, whole.

Pure rules, one per situation (task 319 round 4):

- ``text_misfit``, the exact rule: a text a tainted write stores must be
  what the card shows, character for character -- no hidden or control
  character, single U+0020 spaces between words, nothing at either end,
  at most ``EXCERPT_LIMIT`` characters.
- ``change_misfit``, a SOUL.md change in a conversation that read no
  outside content: the added lines compared with their whitespace
  collapsed (hidden and control characters refused), the removed lines
  by length only. This is the rule SOUL.md had before taint existed.
- ``tainted_change_misfit``, a memory change in a tainted conversation:
  each added line by the exact rule, the removed lines by length only
  (they are never stored), and no new line the diff cannot show -- a
  whitespace-only line or a line separator other than a newline.
"""

import unicodedata
from collections import Counter
from typing import Literal

from maxd.approvals.summary import clean_label
from maxd.hidden_text import is_hidden_character
from maxd.memory.diff import LineChange, LineCounts

#: Stored rows are read back cut to 300 characters, so a card row stays under it.
EXCERPT_LIMIT = 280

#: The longest command line a shell card shows whole (task 321); a longer
#: one is refused before the gate.
COMMAND_LIMIT = 4000

#: The whitespace a full-text row keeps as it is: newlines and tabs.
_KEPT_WHITESPACE = frozenset("\n\t")

#: Why a text or change does not fit the card.
CardMisfit = Literal["size", "whitespace", "hidden"]

#: The reasons of the whitespace-collapsed comparison, which has no
#: whitespace rule.
CollapsedMisfit = Literal["size", "hidden"]

#: What ``str.splitlines`` splits on besides ``\n`` and ``\r``: vertical
#: tab, form feed, the file, group and record separators, next line, and
#: the Unicode line and paragraph separators.
_LINE_SEPARATORS = frozenset("\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")


def joined_lines(lines: tuple[str, ...]) -> str:
    """Lines as one card row."""
    return " / ".join(lines)


def _fits_length(text: str) -> bool:
    return len(clean_label(text, EXCERPT_LIMIT + 1)) <= EXCERPT_LIMIT


def _is_hidden_or_control(char: str) -> bool:
    return is_hidden_character(char) or (
        unicodedata.category(char)[0] == "C" and not char.isspace()
    )


def text_misfit(text: str) -> CardMisfit | None:
    """The exact rule: why ``text`` is not shown whole and as stored, or None.

    ``clean_label`` drops control and format characters and collapses
    whitespace runs, and default-ignorable or blank-rendering characters
    in other categories survive it, so any of them could carry text the
    owner never sees (task 319, rounds 2 and 3).
    """
    if any(_is_hidden_or_control(char) for char in text):
        return "hidden"
    if text != " ".join(text.split()):
        return "whitespace"
    if clean_label(text, len(text) + 1) != text:
        # The checks above restate what the card drops; this holds them
        # to the card's own rendering if the two ever drift apart.
        return "hidden"
    return None if _fits_length(text) else "size"


def command_misfit(text: str) -> CardMisfit | None:
    """Why the card cannot show a command line whole, as written, or None.

    The card shows the line verbatim, newlines and tabs included, up to
    ``COMMAND_LIMIT`` characters: only a hidden or control character (other
    than a newline or a tab) or a longer line does not fit.
    """
    if any(_is_hidden_or_control(c) for c in text if c not in _KEPT_WHITESPACE):
        return "hidden"
    return None if len(text) <= COMMAND_LIMIT else "size"


def full_text_row(text: str) -> str:
    """A stored full-text row read back: control characters other than a
    newline or a tab dropped, cut at ``COMMAND_LIMIT``. Never collapsed."""
    kept = (c for c in text if c in _KEPT_WHITESPACE or not _is_hidden_or_control(c))
    return "".join(kept)[:COMMAND_LIMIT]


def stored_text_fits_card(text: str) -> bool:
    """True when a card row shows ``text`` whole and exactly as stored."""
    return text_misfit(text) is None


def _collapsed_misfit(text: str) -> CollapsedMisfit | None:
    """Hidden and control characters refused, whitespace compared collapsed."""
    if any(is_hidden_character(char) for char in text):
        return "hidden"
    cleaned = clean_label(text, len(text))
    if cleaned != " ".join(text.split()):
        return "hidden"
    return None if len(cleaned) <= EXCERPT_LIMIT else "size"


def change_misfit(change: LineChange | LineCounts) -> CollapsedMisfit | None:
    """Why an untainted SOUL.md change does not fit the card, or None."""
    if isinstance(change, LineCounts):
        return "size"
    if misfit := _collapsed_misfit(joined_lines(change.added)):
        return misfit
    return None if _fits_length(joined_lines(change.removed)) else "size"


def change_fits_card(change: LineChange | LineCounts) -> bool:
    """True when an untainted SOUL.md change fits the card."""
    return change_misfit(change) is None


def _blank_lines(lines: list[str]) -> Counter[str]:
    return Counter(line for line in lines if line and not line.strip())


def _carriage_lines(lines: list[str]) -> Counter[str]:
    return Counter(line for line in lines if "\r" in line)


def adds_unshown_lines(before: str, after: str) -> bool:
    """Whether ``after`` holds a line break or line the diff never shows.

    ``line_change`` drops lines whose ``strip()`` is empty, so a new
    whitespace-only line would reach the file unseen; a line separator
    other than ``\\n`` splits a line the owner reads as one. A ``\\r`` is
    kept only on a line the old content already has, as it is.
    """
    if any(char in _LINE_SEPARATORS for char in after):
        return True
    old, new = before.split("\n"), after.split("\n")
    if _blank_lines(new) - _blank_lines(old):
        return True
    return bool(_carriage_lines(new) - _carriage_lines(old))


def tainted_change_misfit(
    before: str, after: str, change: LineChange | LineCounts
) -> CardMisfit | None:
    """Why a tainted memory change does not fit the card, or None."""
    if isinstance(change, LineCounts):
        return "size"
    if adds_unshown_lines(before, after):
        return "whitespace"
    for line in change.added:
        if misfit := text_misfit(line):
            return misfit
    if not _fits_length(joined_lines(change.added)):
        return "size"
    return None if _fits_length(joined_lines(change.removed)) else "size"
