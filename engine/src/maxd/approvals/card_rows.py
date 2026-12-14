"""The approval card's shape and the row helpers every card shares."""

from dataclasses import dataclass

from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalDetail,
    ApprovalIcon,
    ApprovalTitleArgs,
    ApprovalTitleKey,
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
}


@dataclass(frozen=True, slots=True)
class ApprovalPresentation:
    title_key: ApprovalTitleKey
    title_args: ApprovalTitleArgs
    icon: ApprovalIcon
    details: tuple[ApprovalDetail, ...]


def row(label: str, value: str, sensitive: bool = False) -> ApprovalDetail | None:
    return ApprovalDetail(label, value, sensitive) if value else None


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
