"""The approval cards for iMessage: a send, and a read (task 611).

Split from :mod:`maxd.approvals.presentation` (the 400-line limit). The
owner approves the recipient and the text itself, so the card shows both
whole and visibly exact, the way a shell command's card does
(review 528 r1, H1): nothing is cut or folded, newlines and tabs read as
markers, and direction overrides, zero-width and other format characters
read as escapes, so the recipient sees nothing the card hid. The text is
chunked across ``command``-kind rows under the stored-row limit; that row
kind also makes every push and Mac notification for it open-only, so the
owner reads the card before deciding (H2). The rows are not marked
sensitive (L3): a sensitive row is masked in the apps, and the owner
approves this text, as with a memory write's card; ``target_details``
still keeps it out of the API and event logs. A read names the app and the
action instead of the raw tool (review 528 r2, N4), and a code read also
names the page's full host (N3).
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.summary import clean_label, visible_command
from maxd.approvals.types import ApprovalDetail, ApprovalPresentation, ApprovalTitleArgs

#: Stored rows are read back cut to 300 characters, so a chunk stays under it.
_CHUNK = 280


def message_rows(text: str, label: str = "Message") -> tuple[ApprovalDetail, ...]:
    """The text as ``command``-kind rows, whole and with invisibles shown.

    A schedule's prompt uses it too (``label`` "Schedule", review-524)."""
    shown = visible_command(text)
    chunks = [shown[index : index + _CHUNK] for index in range(0, len(shown), _CHUNK)]
    return tuple(
        ApprovalDetail(
            label if len(chunks) == 1 else f"{label} {index + 1}/{len(chunks)}",
            chunk,
            kind="command",
        )
        for index, chunk in enumerate(chunks)
    )


def message_presentation(
    category_row: ApprovalDetail, target: ToolTarget, action: str = "send"
) -> ApprovalPresentation:
    recipient = visible_command(target.name)
    return ApprovalPresentation(
        "desktop_control_app",
        ApprovalTitleArgs(app="Messages", control=clean_label(target.name, 100)),
        "mail",
        (
            ApprovalDetail("App", f"Messages ({clean_label(target.app_bundle_id, 160)})"),
            ApprovalDetail("Action", action),
            ApprovalDetail("To", recipient[:_CHUNK]),
            *message_rows(target.text or ""),
            category_row,
        ),
    )


def messages_read_presentation(
    tool: str, category_row: ApprovalDetail, target: ToolTarget
) -> ApprovalPresentation:
    """The read card for ``messages_read`` and ``one_time_code`` (task 611).

    The headline is the desktop app-read wording (English and Turkish
    in the apps' catalog) naming Messages; a Messages-specific title
    kind would add title_key enum values the stable-baseline compat
    gate cannot yet prove old apps tolerate, so the lead deferred it
    to a follow-up after the next stable tag. The rows and the push
    body stay specific (review 528 r2, N4): ``one_time_code`` names
    the full page host on a Site row, so the owner sees exactly which
    site the code goes to (N3), never only the registrable domain.
    """
    host = clean_label(target.name, 254)
    code = tool == "one_time_code"
    return ApprovalPresentation(
        "desktop_read_app",
        ApprovalTitleArgs(app="Messages", site=host if code else ""),
        "mail",
        (
            ApprovalDetail("App", f"Messages ({clean_label(target.app_bundle_id, 160)})"),
            ApprovalDetail("Action", "read"),
            *((ApprovalDetail("Site", host),) if host else ()),
            category_row,
        ),
    )
