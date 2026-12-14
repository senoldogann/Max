"""Which permission categories a tool call falls under, and when it asks.

Pure: the gate (``approval_gate``) reads the policy and the run state;
these functions only map a tool and its target to categories and say
whether a call asks whatever the mode. Split out of the gate to keep it
under the file limit (review-522-r1).
"""

from maxd.agent.gate.classifier import RiskCategory, classify
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.targets import classifier_target
from maxd.schedules.models import ApprovalMode
from maxd.store.gate_state import GateState
from maxd.store.policy import CATEGORIES, CategoryId, effective_result

RISK: dict[RiskCategory, CategoryId] = {
    RiskCategory.PAYMENT: "payment",
    RiskCategory.SEND: "send",
    RiskCategory.DELETE: "delete",
    RiskCategory.SYSTEM_SETTINGS: "system_settings",
    # An unreadable click asks under the send choice: no wire category
    # names it, and a form commit it might be is most often a send.
    RiskCategory.UNKNOWN: "send",
}

#: The Mail tools ask in every mode, Full Auto included, until conversation
#: taint (task 319) can tell a chat that read a web page from one that did
#: not: a page could otherwise have Max search, read and draft mail with no
#: card (review-522-r1). A Block on Mac control still refuses them.
MAIL_TOOLS = frozenset({"mail_search", "mail_read", "mail_draft"})


def line_category(tool: str, target: ToolTarget) -> CategoryId | None:
    """The category the sink's gate line names: the primary one, else the first.

    A goal tool has no category at all, so its line carries none rather than
    failing the check it reports on.
    """
    categories, primary = applicable(tool, target)
    if primary is not None:
        return primary
    return categories[0] if categories else None


def tool_category(tool: str) -> CategoryId | None:
    """The tool's own category; goal tools have none, risk only.

    ``web_fetch`` reads a page over plain HTTP, so it is web browsing like the
    browser tools: a Block refuses it and an Ask asks (task 325 review).
    """
    if tool.startswith("browser_") or tool == "web_fetch":
        return "web_browsing"
    if tool == "fill_secret":
        # A fill can sign in, so it is web browsing on the top-level host.
        return "web_browsing"
    if tool.startswith("desktop_"):
        return "desktop_control"
    if tool.startswith("mail_"):
        # Max reads and drafts in Apple Mail by controlling the app
        # (task 612), so Mac control governs it: a Block refuses every
        # Mail call, and every other choice asks (``always_asks``).
        return "desktop_control"
    if tool.startswith("memory_"):
        return "memory"
    return None


def applicable(tool: str, target: ToolTarget) -> tuple[tuple[CategoryId, ...], CategoryId | None]:
    """Applicable categories in catalog order, and the most specific one.

    The most specific is the resolved risk category when there is one,
    else the tool category; it drives the card's summary and the single
    ``category`` older readers see.
    """
    own = tool_category(tool)
    if tool == "memory_write" and target.name == "soul":
        # A SOUL.md write changes standing behavior: system settings on top
        # of memory, so a Block on either refuses it.
        risk: CategoryId | None = "system_settings"
    else:
        risk = RISK.get(classify(classifier_target(tool, target)).category)
    found = {category for category in (own, risk) if category is not None}
    return tuple(category for category in CATEGORIES if category in found), risk or own


def never_asks(tool: str) -> bool:
    """``memory_recall`` reads the owner's own past chats: a Memory
    Block refuses it, but an Ask never turns the read into a card."""
    return tool == "memory_recall"


def always_asks(tool: str, target: ToolTarget) -> bool:
    """A SOUL.md write asks in every mode, Full Auto included (owner
    decision 2026-12-11). A Block still refuses it; an Allow or the mode
    cannot relax it below Ask. So does giving a page a file the run did
    not download itself (task 327): the upload happens after the run read
    a web page, so the instruction may have come from the page, and a file
    that leaves the Mac cannot be taken back. A file the run downloaded
    itself reaches the gate as ``upload_run_file``, never ``upload``. The
    Mail tools ask too (``MAIL_TOOLS``)."""
    if tool == "memory_write" and target.name == "soul":
        return True
    if tool in MAIL_TOOLS:
        return True
    # Loading an extension is code that sees every page and every sign-in and is
    # loaded again at each start (task 560): both cards are asked in every mode.
    if tool == "browser_extension_load" and target.action in ("install", "persistence"):
        return True
    return tool == "browser_upload" and target.action == "upload"


def blocking_category(
    state: GateState, categories: tuple[CategoryId, ...], mode: ApprovalMode
) -> CategoryId | None:
    """The first applicable Block in catalog order, from one snapshot.

    An unreadable policy blocks categorized tools, reported against
    their first applicable category.
    """
    if not categories:
        return None
    if state.policy is None:
        return categories[0]
    for category in categories:
        if effective_result(category, state.policy.choice_for(category), mode) == "block":
            return category
    return None


def blocked_reason(category: CategoryId) -> str:
    return f"Blocked by permissions: {category}. Do not retry this or an equivalent action."
