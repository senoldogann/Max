"""The approval card for one Mac clipboard call (task 631).

Split from :mod:`maxd.approvals.presentation` (the 400-line limit). The
rows show the action and the stored text the call touches, cut to the
card's excerpt limit. Nothing here reaches the model.
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.card_fit import EXCERPT_LIMIT
from maxd.approvals.card_rows import row, rows
from maxd.approvals.summary import clean_label
from maxd.approvals.types import ApprovalDetail, ApprovalPresentation, ApprovalTitleArgs


def _excerpt(text: str) -> str:
    """Text for a card row, cleaned and cut to ``EXCERPT_LIMIT`` with an ellipsis."""
    flat = clean_label(text, EXCERPT_LIMIT + 1)
    return flat if len(flat) <= EXCERPT_LIMIT else flat[: EXCERPT_LIMIT - 1] + "…"


def clipboard_presentation(
    target: ToolTarget, category_row: ApprovalDetail
) -> ApprovalPresentation:
    """The card for a clipboard read or write; ``category_row`` is the caller's category row."""
    return ApprovalPresentation(
        "generic",
        ApprovalTitleArgs(control="Mac clipboard"),
        "generic",
        rows(
            row("Action", clean_label(target.action, 32)),
            row("Control", "Mac clipboard"),
            *(row(label, _excerpt(value)) for label, value in target.stored),
            category_row,
        ),
    )
