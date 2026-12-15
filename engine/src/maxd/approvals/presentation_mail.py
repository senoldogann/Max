"""The approval card for one Apple Mail call (task 612, review-522-r2).

Split from :mod:`maxd.approvals.presentation` (the 400-line limit). Every
Mail call asks, so its card is the consent: it must show exactly what the
owner is approving, whole, with invisible and bidi characters made
visible like the shell card. Nothing here reaches the model.
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.summary import clean_label, visible_command
from maxd.approvals.types import (
    ApprovalDetail,
    ApprovalDetailKind,
    ApprovalPresentation,
    ApprovalTitleArgs,
    ApprovalTitleKey,
)

#: One row's value: below the 300 characters a stored row is read back at,
#: so a long value arrives as several rows instead of being cut.
ROW_LIMIT = 280


def _chunks(label: str, value: str, kind: ApprovalDetailKind = "detail") -> list[ApprovalDetail]:
    """Rows for one whole value, chunked under the stored-row limit."""
    pieces = [value[index : index + ROW_LIMIT] for index in range(0, len(value), ROW_LIMIT)]
    return [
        ApprovalDetail(
            label if len(pieces) == 1 else f"{label} {index}/{len(pieces)}", piece, kind=kind
        )
        for index, piece in enumerate(pieces, start=1)
    ]


def mail_presentation(target: ToolTarget, tool: str, category: str) -> ApprovalPresentation:
    """The card for a Mail call: recipients, subject and body, a query, or a message.

    ``category`` is the card's own word for the category (the caller's
    label), so this module needs no copy of the table. The body chunks
    across rows under the stored-row limit, so the tool's length cap keeps
    every chunk readable.
    """
    bundle = clean_label(target.app_bundle_id, 160)
    action = clean_label(target.action, 32) or "act"
    rows: list[ApprovalDetail] = [
        ApprovalDetail("App", bundle),
        ApprovalDetail("Action", action),
    ]
    if tool == "mail_draft":
        for label, value in (
            ("To", ", ".join(visible_command(a) for a in target.mail_to)),
            ("Cc", ", ".join(visible_command(a) for a in target.mail_cc)),
            ("Subject", visible_command(target.mail_subject)),
        ):
            if value:
                rows.extend(_chunks(label, value))
        if target.mail_reply_to:
            rows.extend(_chunks("Reply to", visible_command(target.mail_reply_to)))
            rows.append(ApprovalDetail("Reply all", "yes" if target.mail_reply_all else "no"))
        # ``command`` rows make every push and Mac notification for a draft
        # open-only, as for a Messages send: the owner reads the recipients
        # and the text on the card before deciding (task 632).
        rows.extend(_chunks("Body", visible_command(target.mail_body), kind="command"))
    elif tool == "mail_search":
        rows.append(ApprovalDetail("Mailbox", visible_command(target.mail_mailbox)))
        rows.extend(_chunks("Query", visible_command(target.mail_query)))
        rows.append(
            ApprovalDetail("Days", str(target.mail_days) if target.mail_days is not None else "")
        )
    else:
        if target.mail_sender:
            rows.extend(_chunks("From", visible_command(target.mail_sender)))
        if target.mail_subject:
            rows.extend(_chunks("Subject", visible_command(target.mail_subject)))
        rows.append(ApprovalDetail("Mailbox", visible_command(target.mail_mailbox)))
        rows.extend(_chunks("Message-ID", visible_command(target.mail_message_id)))
    rows.append(ApprovalDetail("Category", category))
    key: ApprovalTitleKey = (
        "desktop_read_app" if tool in ("mail_search", "mail_read") else "desktop_control_app"
    )
    return ApprovalPresentation(key, ApprovalTitleArgs(app=bundle), "mail", tuple(rows))
