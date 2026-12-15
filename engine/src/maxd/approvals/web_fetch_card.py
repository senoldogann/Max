"""The approval card for ``web_fetch``: the host first, then the whole address.

Split from :mod:`maxd.approvals.presentation` (the 400-line limit). The called
server reads the full address, path and query, so the card shows all of it
(task 358). While the conversation is tainted the fetch is a send and carries
its own title kind, which the apps do not know yet: they read it as the
generic title for the category, and its notification offers Open and Deny
only, because the summary names only the host and the query is on the card.
Untainted, under a Web browsing Ask, it reads as reading the site, address
rows and all.
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.address_rows import address_rows
from maxd.approvals.card_rows import category_row, row, rows, site_icon
from maxd.approvals.summary import punycode_host
from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalPresentation,
    ApprovalTitleArgs,
    ApprovalTitleKey,
)


def web_fetch_presentation(category: ApprovalCategory, target: ToolTarget) -> ApprovalPresentation:
    """A fetch's card: the punycode host, then the full address, query in full."""
    host = punycode_host(target.url)
    key: ApprovalTitleKey = "web_fetch_send" if category == "send" else "browser_read_site"
    return ApprovalPresentation(
        key,
        ApprovalTitleArgs(site=host),
        site_icon(host),
        rows(row("Site", host), *address_rows(target.url), category_row(category)),
    )
