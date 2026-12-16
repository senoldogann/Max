"""The approval card of a memory write (IDENTITY.md, SOUL.md or MEMORY.md).

Split from :mod:`maxd.approvals.presentation` (the 400-line limit): the
owner approves the text itself, so the card shows an excerpt of it, and
the same text rides whole in ``full_text`` (task 361) for a client that
declares it.
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.card_fit import excerpt, joined_lines
from maxd.approvals.card_rows import category_row, row, rows
from maxd.approvals.full_text import full_text_value
from maxd.approvals.summary import clean_label
from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalDetail,
    ApprovalFullTextRow,
    ApprovalPresentation,
    ApprovalTitleArgs,
    ApprovalTitleKey,
)
from maxd.memory.diff import LineCounts, change_counts


def _full_textrow(label: str, value: str) -> ApprovalFullTextRow | None:
    return ApprovalFullTextRow(label, value) if value else None


def _memory_text(
    target: ToolTarget,
) -> tuple[tuple[ApprovalDetail | None, ...], tuple[ApprovalFullTextRow, ...]]:
    """What the owner approves: appended text, or a rewrite's added and
    removed lines. Details keep today's excerpt; the same text rides
    verbatim in ``full_text`` (task 361) for a declaring client. Over
    the row bound it is refused before the gate, never cut here."""
    change = target.change
    if change is None:
        text = target.text
        if text is None:
            return (), ()
        whole = _full_textrow("Text", text)
        return (row("Text", excerpt(text)),), (whole,) if whole else ()
    if isinstance(change, LineCounts):
        return (row("Change", change_counts(change)),), ()
    whole = tuple(
        row
        for row in (
            _full_textrow("Adds", full_text_value(change.added)),
            _full_textrow("Removes", full_text_value(change.removed)),
        )
        if row is not None
    )
    return (
        row("Change", change_counts(change)),
        row("Adds", excerpt(joined_lines(change.added))),
        row("Removes", excerpt(joined_lines(change.removed))),
    ), whole


def memory_presentation(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    names: dict[str, str] = {"identity": "IDENTITY.md", "soul": "SOUL.md"}
    file = names.get(target.name or "", "MEMORY.md")
    key: ApprovalTitleKey = "memory_append" if target.action == "memory_append" else "memory_edit"
    # A forget shows key and count only; the card is stored.
    count = len(target.forgotten)
    forgotten = (
        row(
            "Forget",
            f"{', '.join(clean_label(k, 40) for k in target.forgotten)} "
            f"({count} {'entry' if count == 1 else 'entries'})",
        )
        if count
        else None
    )
    text_rows, full_text = _memory_text(target)
    return ApprovalPresentation(
        key,
        ApprovalTitleArgs(file=file),
        "memory",
        rows(
            row("File", file),
            row("Action", clean_label(target.action, 32)),
            forgotten,
            *text_rows,
            category_row(category),
        ),
        full_text,
    )
