"""The row helpers and icon every approval card shares."""

from maxd.approvals.card_fit import EXCERPT_LIMIT
from maxd.approvals.summary import visible_command
from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalDetail,
    ApprovalDetailKind,
    ApprovalIcon,
)

_MAIL_HOSTS = frozenset(
    {"mail.google.com", "outlook.live.com", "outlook.office.com", "outlook.office365.com"}
)
_CATEGORY_LABELS = {
    "web_browsing": "Web browsing",
    "desktop_control": "Mac control",
    "memory": "Memory",
    "payment": "Payment",
    "send": "Send",
    "delete": "Delete",
    "system_settings": "System settings",
    "run_commands": "Run commands",
}


def row(
    label: str, value: str, sensitive: bool = False, kind: ApprovalDetailKind = "detail"
) -> ApprovalDetail | None:
    return ApprovalDetail(label, value, sensitive, kind) if value else None


def rows(*items: ApprovalDetail | None) -> tuple[ApprovalDetail, ...]:
    return tuple(item for item in items if item is not None)


def category_row(category: ApprovalCategory) -> ApprovalDetail:
    return ApprovalDetail("Category", _CATEGORY_LABELS[category])


def site_icon(host: str) -> ApprovalIcon:
    if host == "github.com" or host.endswith(".github.com"):
        return "github"
    if host in _MAIL_HOSTS:
        return "mail"
    return "browser"


def command_rows(label: str, text: str | None) -> list[ApprovalDetail | None]:
    """Code the owner approves, whole and visibly exact, chunked across
    rows under the stored-row limit; the card scrolls (review-424)."""
    shown = visible_command(text)
    chunks = [shown[index : index + EXCERPT_LIMIT] for index in range(0, len(shown), EXCERPT_LIMIT)]
    return [
        row(
            label if len(chunks) == 1 else f"{label} {index + 1}/{len(chunks)}",
            chunk,
            kind="command",
        )
        for index, chunk in enumerate(chunks)
    ]
