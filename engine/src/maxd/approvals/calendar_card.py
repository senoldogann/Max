"""The approval card for the agent's calendar and reminder writes (review-429).

Split from :mod:`maxd.approvals.presentation` (the 400-line limit).
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.card_rows import category_row, row, rows
from maxd.approvals.summary import clean_label
from maxd.approvals.types import ApprovalCategory, ApprovalPresentation, ApprovalTitleArgs
from maxd.calendar.logic import MAX_TEXT_CHARS


def calendar_write(
    tool: str, category: ApprovalCategory, target: ToolTarget
) -> ApprovalPresentation:
    """Adding one event or reminder: its title, when, and where it lands.

    The headline names the item so the owner recognizes the request; the
    When row is built by the engine from the resolved instants, never from
    the model's words, and the calendar or list row appears only when the
    owner named one (the default is the Mac's own). A Location row shows
    where the event happens when one was given (review-429).
    """
    event = tool == "calendar_create_event"
    return ApprovalPresentation(
        "calendar_create_event" if event else "calendar_create_reminder",
        # The whole title the tool accepts, never a cut one (review-429).
        ApprovalTitleArgs(control=clean_label(target.name, MAX_TEXT_CHARS)),
        "calendar",
        rows(
            row("When", clean_label(target.when, 80)),
            row("Location", clean_label(target.location, MAX_TEXT_CHARS)),
            row("Calendar" if event else "List", clean_label(target.place, MAX_TEXT_CHARS)),
            category_row(category),
        ),
    )
