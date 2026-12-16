"""The approval card for filling a saved entry (tasks 359, 311), and the
redaction of a run's filled secrets from any card."""

from collections.abc import Callable
from dataclasses import replace

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.card_rows import category_row, row, rows, site_icon
from maxd.approvals.summary import clean_label, display_host
from maxd.approvals.types import ApprovalCategory, ApprovalPresentation, ApprovalTitleArgs


def fill_secret_card(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    """The fill card: it names the saved login, not a control.

    The summary carries the sentence — "Fill the saved password for
    <entry label> (<username>) on <host>" (see ``approval_summary``) —
    and the title args and rows name the same login, with the field
    ref and label as detail. The title kind stays
    ``browser_use_control``: a new kind is a breaking enum value for
    the installed app until a stable build reads ``title_key`` openly
    (the compat gate against stable-20261213 says so), and an API
    version bump is not this card's to spend. The secret never reaches
    the target, so it cannot reach the card.
    """
    host = display_host(target.url)
    entry = clean_label(target.fill_entry_label, 100)
    username = clean_label(target.fill_username, 100)
    field_ref = clean_label(target.fill_field_ref, 32)
    field_name = clean_label(target.name, 100)
    field = f'{field_ref} "{field_name}"' if field_ref and field_name else field_ref or field_name
    if target.fill_kind == "card":
        # The payment card (task 311): merchant host, the field-frame
        # host when it differs, brand + last4, and the amount as the
        # page shows it — "amount not shown on page" when it does not,
        # never an invented amount. Filling may sign in or charge:
        # pages submit on input, change or blur.
        brand = clean_label(target.fill_card_brand, 32)
        last4 = clean_label(target.fill_card_last4, 4)
        card = f"{brand} ending {last4}" if brand and last4 else entry
        frame_host = clean_label(target.fill_frame_host, 160)
        amount = clean_label(target.fill_amount, 80) or "amount not shown on page"
        return ApprovalPresentation(
            "browser_use_control",
            ApprovalTitleArgs(site=host, entry=entry, username=username),
            site_icon(host),
            rows(
                row("Site", host),
                row("Card", card),
                row("Card field site", frame_host if frame_host != host else ""),
                row("Amount", amount),
                row("Effect", "Filling this card may sign in or charge it."),
                row("Field", field),
                category_row(category),
            ),
        )
    return ApprovalPresentation(
        "browser_use_control",
        ApprovalTitleArgs(site=host, entry=entry, username=username),
        site_icon(host),
        rows(
            row("Site", host),
            row(
                {"address": "Saved address", "personal_info": "Saved personal info"}.get(
                    target.fill_kind or "", "Saved login"
                ),
                entry,
            ),
            row("Username", username),
            row("Field", field),
            category_row(category),
        ),
    )


def redacted_presentation(
    presentation: ApprovalPresentation, redact: Callable[[str], str]
) -> ApprovalPresentation:
    """The card with ``redact`` (the run's filled secrets) applied to its
    title args and rows."""
    args = presentation.title_args
    return replace(
        presentation,
        title_args=ApprovalTitleArgs(
            site=redact(args.site),
            app=redact(args.app),
            control=redact(args.control),
            goal=redact(args.goal),
            file=redact(args.file),
            entry=redact(args.entry),
            username=redact(args.username),
        ),
        details=tuple(
            replace(detail, value=redact(detail.value)) for detail in presentation.details
        ),
        full_text=tuple(replace(row, value=redact(row.value)) for row in presentation.full_text),
    )
