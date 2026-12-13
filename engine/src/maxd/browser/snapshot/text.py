"""Page text for the model: fencing untrusted content, squeezing, and a field's near controls."""

import re
from collections.abc import Sequence

from maxd.browser.snapshot.nodes import SnapshotLine, parents

_BLANK_RUNS: re.Pattern[str] = re.compile(r"\n{3,}")
# How far up from a field, and over how many lines, the buttons that Enter in it may press are
# looked for: a composer's Send sits beside its box, two or three levels up at most; a whole page
# is no field's surroundings.
_NEAR_LEVELS: int = 3
_NEAR_LINES: int = 80
_PRESSED_ROLES: frozenset[str] = frozenset({"button", "menuitem"})


def _unclosing(body: str, tag: str) -> str:
    """``body`` with every closing tag of ``tag`` in it broken (``<\\/tag``), whatever its case, so
    that only the end of the fence it goes in closes that fence."""
    return re.sub(rf"</(?={re.escape(tag)})", r"<\\/", body, flags=re.IGNORECASE)


def _without_trailing_blanks(text: str) -> str:
    """``text`` with the spaces and tabs at the end of each line taken off, in time that grows
    with its length."""
    return "\n".join(line.rstrip(" \t") for line in text.split("\n"))


def fence_untrusted(url: str, body: str, nonce: str) -> str:
    """Wrap page-derived text so the prompt can state that everything inside is data and only
    ``nonce`` closes it.

    The address is the server's word too (a redirect names it), so a closing tag in it is broken
    like one in the body.
    """
    safe: str = _unclosing(body, "web_content")
    address: str = _unclosing(url, "web_content")
    quoted: str = '"' + address.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return f'<web_content nonce="{nonce}" url={quoted}>\n{safe}\n</web_content nonce="{nonce}">'


def squeeze_text(text: str) -> str:
    """Page text without trailing blanks and with at most one empty line in a row."""
    return _BLANK_RUNS.sub("\n\n", _without_trailing_blanks(text.replace("\r\n", "\n"))).strip()


def _buttons(block: Sequence[SnapshotLine]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(line.text.strip() for line in block if line.role in _PRESSED_ROLES))


def _subtree(lines: Sequence[SnapshotLine], index: int) -> list[SnapshotLine]:
    """The line ``index`` and the lines under it."""
    depth: int = lines[index].depth
    block: list[SnapshotLine] = [lines[index]]
    for line in lines[index + 1 :]:
        if line.depth <= depth:
            break
        block.append(line)
    return block


def controls_near(lines: Sequence[SnapshotLine], ref: str) -> tuple[str, ...]:
    """The lines of the buttons that Enter in the field ``ref`` may press: those of the form the
    field is in, however deep the field sits in it, when the snapshot shows the form; else those
    under each of its ancestors up to ``_NEAR_LEVELS`` levels, while an ancestor holds at most
    ``_NEAR_LINES`` lines, where a page puts the button that sends what the field holds (a
    composer's Send beside its box). Empty when the field is not in the view or no button is near
    it."""
    index: int | None = next((number for number, line in enumerate(lines) if line.ref == ref), None)
    if index is None:
        return ()
    parent_of: list[int | None] = parents(lines)
    ancestors: list[int] = []
    ancestor: int | None = parent_of[index]
    while ancestor is not None:
        ancestors.append(ancestor)
        ancestor = parent_of[ancestor]
    form: int | None = next((number for number in ancestors if lines[number].role == "form"), None)
    if form is not None:
        return _buttons(_subtree(lines, form))
    found: dict[str, None] = {}
    for number in ancestors[:_NEAR_LEVELS]:
        block: list[SnapshotLine] = _subtree(lines, number)
        if len(block) > _NEAR_LINES:
            break
        found.update(dict.fromkeys(_buttons(block)))
    return tuple(found)
