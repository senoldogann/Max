"""The approval cards for a web fetch and for giving a page files.

Split from :mod:`maxd.approvals.presentation` (the 400-line limit, task 358);
that module's ``approval_presentation`` dispatches here.
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.address_rows import address_rows
from maxd.approvals.card_rows import category_row, row, rows, site_icon
from maxd.approvals.summary import clean_label, display_host, display_origin
from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalPresentation,
    ApprovalTitleArgs,
    ApprovalTitleKey,
)


def web_fetch_card(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    """A fetch: the host first, then the full address, query in full.

    While the conversation is tainted the fetch is a send (task 358)
    and carries its own title kind, which the apps do not know yet:
    they read it as the generic title for the category, and its
    notification offers Open and Deny only, because the summary names
    only the host and the query is on the card. Untainted, under a Web
    browsing Ask, it reads as reading the site, address rows and all.
    """
    host = display_host(target.url)
    key: ApprovalTitleKey = "web_fetch_send" if category == "send" else "browser_read_site"
    return ApprovalPresentation(
        key,
        ApprovalTitleArgs(site=host),
        site_icon(host),
        rows(
            row("Site", host),
            *address_rows(target.url),
            category_row(category),
        ),
    )


def upload_card(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    """Giving a page files: the card names every file in full.

    The name carries each file's resolved path and its size; paths are
    capped at 280 characters before they reach the gate, so 300 keeps the
    whole row, size included, where the stored rows are cut. A drop on a
    drop zone (task 504) adds a Control row naming the zone and reads
    "drop": for a file input the input is implied by the site, for a drop
    area the owner must see where the files go. A file the run
    downloaded also names where it came from (task 398), one row per
    distinct origin, so the owner sees both sites when they differ; an
    origin Max does not know reads as unknown, never as the Site row.
    """
    host = display_host(target.url)
    return ApprovalPresentation(
        "browser_use_control",
        ApprovalTitleArgs(site=host),
        site_icon(host),
        rows(
            # The origin, not the bare host: scheme and a non-default port
            # are part of which site receives the file (task 327).
            row("Site", display_origin(target.url)),
            *(
                row(
                    "Downloaded from",
                    clean_label(display_origin(source) or source, 300)
                    if source
                    else "unknown site",
                )
                for source in target.downloaded_from
            ),
            row("Action", "drop" if target.drop_target else "upload"),
            row(
                "Control",
                clean_label(target.drop_target, 100)
                or (clean_label(target.role, 80) if "chooser" in (target.role or "") else ""),
            ),
            row("Files", clean_label(target.name, 300)),
            category_row(category),
        ),
    )
