"""The approval card of a file tool (task 322).

The path is elided in the middle, so the file's own name always shows
however deep a model pads the folders. A change outside the workspace
shows what it writes: the text of a new file, or the added and removed
lines of a diff, each row capped at :data:`EXCERPT_LIMIT` like a memory
write's, with :data:`TRUNCATED` when cut, and a ``+N lines, -N lines``
row for every kind so a cut row never hides how much more there is. A
tainted run is refused before any card whose text would be cut
(:func:`review_cut`). The whole text stays in the approval record
(``target_details``).
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.card_fit import EXCERPT_LIMIT, joined_lines
from maxd.approvals.card_rows import rows as _rows
from maxd.approvals.summary import clean_label
from maxd.approvals.types import ApprovalDetail, ApprovalPresentation, ApprovalTitleArgs
from maxd.files.review import FileReview
from maxd.memory.diff import LineChange, change_counts

#: The title's room for the path (the apps cut ``control`` at 100).
TITLE_PATH_LIMIT = 100
#: What a cut row ends with, so the owner sees there is more.
TRUNCATED = " … [truncated]"
_ELLIPSIS = "…"


def elided_path(path: str, limit: int) -> str:
    """``path`` cleaned and, when longer than ``limit``, cut in the middle.

    The last part (the file's name) is kept whole when it fits, then as
    much of the start as there is room for.
    """
    flat = clean_label(path, len(path) + 1)
    if len(flat) <= limit:
        return flat
    head, _, name = flat.rpartition("/")
    tail = f"/{name}" if head else name
    if len(tail) + len(_ELLIPSIS) >= limit:
        return _ELLIPSIS + tail[-(limit - len(_ELLIPSIS)) :]
    room = limit - len(tail) - len(_ELLIPSIS)
    return flat[:room] + _ELLIPSIS + tail


def capped(text: str) -> str:
    """``text`` as one card row, cut to :data:`EXCERPT_LIMIT` with :data:`TRUNCATED`."""
    flat = clean_label(text, len(text) + 1)
    if len(flat) <= EXCERPT_LIMIT:
        return flat
    return flat[: EXCERPT_LIMIT - len(TRUNCATED)] + TRUNCATED


def _row(label: str, value: str) -> ApprovalDetail | None:
    return ApprovalDetail(label, value) if value else None


def _counts(review: FileReview) -> str:
    """Worded like a memory change: ``+2 lines, -1 line``."""
    return change_counts(LineChange(review.added, review.removed))


def review_rows(review: FileReview | None) -> tuple[ApprovalDetail | None, ...]:
    """The rows that show what a change writes."""
    if review is None:
        return ()
    match review.kind:
        case "text":
            return (
                _row("Change", _counts(review)),
                _row("Text", capped(review.body) or "(empty)"),
            )
        case "too_large":
            return (
                _row("Change", _counts(review)),
                _row("Size", capped(review.body.split("\n", 1)[0])),
                _row("Adds", capped(joined_lines(review.added))),
            )
        case "diff":
            return (
                _row("Change", _counts(review)),
                _row("Adds", capped(joined_lines(review.added))),
                _row("Removes", capped(joined_lines(review.removed))),
            )


def review_cut(review: FileReview) -> bool:
    """Whether a row of this review's card is cut at :data:`EXCERPT_LIMIT`,
    hiding part of what the change writes (task 322 security review)."""
    shown = (
        (review.body,)
        if review.kind == "text"
        else (joined_lines(review.added), joined_lines(review.removed))
    )
    return any(len(clean_label(text, EXCERPT_LIMIT + 1)) > EXCERPT_LIMIT for text in shown)


def file_title(target: ToolTarget) -> str:
    return elided_path(target.name or "", TITLE_PATH_LIMIT)


def file_rows(target: ToolTarget) -> tuple[ApprovalDetail | None, ...]:
    """The path, the action, and what the change writes."""
    return (
        _row("File", elided_path(target.name or "", EXCERPT_LIMIT)),
        _row("Action", clean_label(target.action, 32)),
        *review_rows(target.file_review),
    )


def file_presentation(category_row: ApprovalDetail, target: ToolTarget) -> ApprovalPresentation:
    """A file tool's card: the path, elided so its name shows, and what a change writes."""
    return ApprovalPresentation(
        "generic",
        ApprovalTitleArgs(control=file_title(target)),
        "generic",
        _rows(*file_rows(target), category_row),
    )
