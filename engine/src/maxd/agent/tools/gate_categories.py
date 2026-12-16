"""Which permission categories a gated tool call falls under.

Split from :mod:`maxd.agent.tools.approval_gate` (review-424-r2, the
400-line limit): pure policy over the tool name and its resolved
target, with no broker, store or run state. The gate reads the policy
and decides; this module only names the categories that decision
covers, which of them is most specific, and the calls that always ask.
"""

from dataclasses import replace

from maxd.agent.gate.classifier import RiskCategory, classify
from maxd.agent.taint import asks_until_taint, asks_when_tainted
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.targets import classifier_target
from maxd.files.categories import file_category, is_file_tool
from maxd.schedules.models import ApprovalMode
from maxd.store.gate_state import GateState
from maxd.store.policy import CATEGORIES, CategoryId, effective_result, taint_asks

_RISK_CATEGORIES: dict[RiskCategory, CategoryId] = {
    RiskCategory.PAYMENT: "payment",
    RiskCategory.SEND: "send",
    RiskCategory.DELETE: "delete",
    RiskCategory.SYSTEM_SETTINGS: "system_settings",
    # An unreadable click asks under the send choice: no wire category
    # names it, and a form commit it might be is most often a send.
    RiskCategory.UNKNOWN: "send",
}
#: A schedule runs the agent unattended later (task 326): System settings
#: stands in for task 320's run_commands, and a delete is a delete.
_SCHEDULE_CATEGORIES: dict[str, CategoryId] = {
    "schedule_create": "system_settings",
    "schedule_delete": "delete",
}


#: Goal and schedule writes have no category of their own; while the
#: conversation is tainted they take Memory for that check, because a
#: goal or a schedule is something Max keeps beyond this chat and the
#: danger is outside text saving itself (lead decision, task 319).
_TAINTED_MEMORY_TOOLS = frozenset({"goal_create", "goal_update_progress", "schedule_create"})


def line_category(tool: str, target: ToolTarget, tainted: bool) -> CategoryId | None:
    """The category the sink's gate line names: the primary one, else the first.

    A goal tool has no category at all, so its line carries none rather than
    failing the check it reports on.
    """
    categories, primary = applicable_categories(tool, target, tainted)
    if primary is not None:
        return primary
    return categories[0] if categories else None


#: The tools that add to the owner's Mac calendar or reminders. They change
#: the owner's own data through an OS framework, outside a web page or an
#: app window, so they are System settings (docs/architecture/calendar.md);
#: reading the calendar stays uncategorised.
CALENDAR_WRITES = frozenset({"calendar_create_event", "reminders_create"})


def tool_category(tool: str, tainted: bool, target: ToolTarget | None = None) -> CategoryId | None:
    """The tool's own category; goal and schedule tools have none of
    their own (risk only), except a tainted write, which is Memory, and a
    schedule write, which is System settings (task 326; in a tainted chat
    it falls under both, see ``applicable_categories``).

    ``web_fetch`` reads a page over plain HTTP, so it is web browsing like the
    browser tools: a Block refuses it and an Ask asks (task 325 review).
    ``watch_video`` reads a video's captions through the same fetch (task 331),
    ``web_search`` reads a result page the same way (task 351), and
    ``present_items`` fetches each card's page and picture (task 626).
    ``flight_search`` calls Kiwi.com's public MCP (task 616), so it is web
    browsing too. A file tool's category comes from the action its path's
    class set (``maxd.files.categories``, task 322), so it needs the target.
    """
    if tool in CALENDAR_WRITES:
        return "system_settings"
    if is_file_tool(tool):
        return file_category(target.action) if target is not None else None
    if tool.startswith(("browser_", "safari_")) or tool in {
        "web_fetch",
        "watch_video",
        "web_search",
        "present_items",
        "flight_search",
    }:
        return "web_browsing"
    if tool == "fill_secret":
        # A fill can sign in, so it is web browsing on the top-level host.
        return "web_browsing"
    if tool == "apple_script":
        # Arbitrary code (task 324): run_commands primary; send and
        # delete also apply (applicable_categories).
        return "run_commands"
    if tool.startswith("desktop_"):
        return "desktop_control"
    if tool.startswith("memory_"):
        return "memory"
    if tool in {"shell_run", "shell_poll", "shell_kill"}:
        return "run_commands"
    if tool in _MAIL_TOOLS:
        # Max reads and drafts in Apple Mail by controlling the app
        # (task 612), so Mac control governs it: a Block refuses every
        # Mail call, and every other choice asks (``asks_until_taint``).
        return "desktop_control"
    if tool in _MESSAGES_TOOLS:
        # Max reads and sends through the Mac's Messages app (task 611), so
        # Mac control governs it: a Block refuses every Messages call
        # (review 528 r1, L4), like the Mail tools.
        return "desktop_control"
    if tainted and tool in _TAINTED_MEMORY_TOOLS:
        return "memory"
    return _SCHEDULE_CATEGORIES.get(tool)


_MESSAGES_TOOLS = frozenset({"messages_read", "messages_send", "message_draft", "one_time_code"})
_MAIL_TOOLS = frozenset({"mail_search", "mail_read", "mail_draft"})
#: Reading the Mail or Messages app through the screen shows the same
#: strangers' words a ``mail_*`` or ``messages_read`` call gates, so a
#: desktop look, search or act on either also asks in every mode (task 632,
#: review-522-r2 finding 2). A Block on Mac control still refuses them.
_SCREEN_MAIL_BUNDLES = frozenset({"com.apple.mail", "com.apple.mobilesms"})


def _kind_category(kind: str) -> CategoryId | None:
    match kind:
        case "delete":
            return "delete"
        case "send":
            return "send"
        case "run_commands" | "always_ask":
            return "run_commands"
        case _:
            return None


def shell_categories(target: ToolTarget) -> tuple[CategoryId, ...]:
    """Extra categories for all classified segments of a shell command.

    The tool's own run_commands category always applies. Delete and Send
    remain distinct risks, so a Block on any of them refuses the command.
    """
    found = {
        category for kind in target.shell_kinds if (category := _kind_category(kind)) is not None
    }
    return tuple(category for category in CATEGORIES if category in found)


def shell_category(target: ToolTarget) -> CategoryId | None:
    """The primary shell category: the primary kind's mapping."""
    primary = target.shell_kind
    return _kind_category(primary) if primary is not None else None


#: Desktop gestures classified as the plain action they act through.
_DESKTOP_CLASSIFIED_AS = {
    "drag": "click",
    "right_click": "click",
    "double_click": "click",
    "expect_text": "read",
}


def desktop_risks(target: ToolTarget) -> tuple[CategoryId, ...]:
    """A ``desktop_act`` step's risk categories, most specific first (task 610).

    A gesture with a second control (a drag's drop target, a right
    click's menu item) is classified on both; the second control comes
    first, as it is the one the operation acts on. A drag nothing
    classifies still asks under the send choice: it moves something
    somewhere.
    """
    resolved = classifier_target("desktop_act", target)
    action = _DESKTOP_CLASSIFIED_AS.get(target.action, target.action)
    primary = _RISK_CATEGORIES.get(classify(replace(resolved, action=action)).category)
    secondary = None
    if target.desktop_destination is not None:
        role, label = target.desktop_destination
        alternate = replace(
            resolved,
            action="menu" if target.action == "right_click" else "click",
            element_role=role,
            element_name=label,
        )
        secondary = _RISK_CATEGORIES.get(classify(alternate).category)
    risks: tuple[CategoryId, ...] = tuple(
        dict.fromkeys(category for category in (secondary, primary) if category is not None)
    )
    return risks or (("send",) if target.action == "drag" else ())


def risk_category(tool: str, target: ToolTarget) -> CategoryId | None:
    if is_file_tool(tool):
        # A file tool has no risk category: its path's words
        # ("delete-me.txt") say nothing about the act, and its category
        # is its own (task 322).
        return None
    if tool == "memory_write" and target.name in ("identity", "soul"):
        # An IDENTITY.md or SOUL.md write changes standing behavior: system settings on top
        # of memory, so a Block on either refuses it.
        return "system_settings"
    if tool == "shell_run":
        return shell_category(target)
    if tool == "apple_script":
        # Not classifier input; send/delete come from the union below.
        return None
    if tool == "desktop_act":
        risks = desktop_risks(target)
        return risks[0] if risks else None
    if tool == "fill_secret" and target.fill_kind == "card":
        # A card fill is a payment by entry kind, not by field labels
        # (task 311): the classifier's card-field detection stays a
        # second net for model-typed text.
        return "payment"
    if tool == "messages_send":
        # An iMessage is a send by what the tool is, not by a control's label.
        return "send"
    return _RISK_CATEGORIES.get(classify(classifier_target(tool, target)).category)


def risk_categories(tool: str, target: ToolTarget, tainted: bool) -> tuple[CategoryId, ...]:
    """Every risk category a check on ``target`` can ask on.

    A shell line's union can ask on a non-primary kind (r4): delete=Allow with send=Ask still
    asks. A desktop gesture with a second control asks on either control's risk (task 610). A
    ``web_fetch`` in a tainted conversation is a send (task 358).
    """
    if tool == "shell_run":
        return shell_categories(target)
    if tool == "desktop_act":
        return desktop_risks(target)
    if tool == "web_fetch" and tainted:
        return ("send",)
    risk = risk_category(tool, target)
    return (risk,) if risk is not None else ()


def applicable_categories(
    tool: str, target: ToolTarget, tainted: bool
) -> tuple[tuple[CategoryId, ...], CategoryId | None]:
    """Applicable categories in catalog order, and the most specific one.

    The most specific is the resolved risk category when there is one,
    else the tool category; it drives the card's summary and the single
    ``category`` older readers see. A tainted ``web_fetch`` is a send
    first, however many other categories it also carries.
    """
    own = tool_category(tool, tainted, target)
    risk = risk_category(tool, target)
    found = {category for category in (own, risk) if category is not None}
    if tool == "web_fetch" and tainted:
        # The called server reads the whole address, path and query, so a
        # fetch chosen after outside text entered can carry data out: it is
        # a send beside web browsing, never instead of it, so a Block on
        # either refuses it, and it is the primary category (task 358).
        found.add("send")
        risk = "send"
    if tool in _SCHEDULE_CATEGORIES:
        # A tainted schedule write is Memory first, yet a Block on the
        # schedule category still refuses it.
        found.add(_SCHEDULE_CATEGORIES[tool])
    if tool == "shell_run":
        # Every kind in the union applies, not only the primary (r4).
        found |= set(shell_categories(target))
    if tool == "desktop_act":
        # Both controls of a two-control gesture apply (task 610).
        found |= set(desktop_risks(target))
    if tool == "desktop_clipboard_write" and tainted:
        # A tainted chat's clipboard replacement can send what an untrusted
        # page wrote: it carries Send on top of Mac control (task 631).
        risk = "send"
        found.add("send")
    if tool == "apple_script":
        # Lead decision (task 324): a script can send and delete, so
        # Send and Delete govern it too (Block refuses, explicit Ask
        # asks); run_commands stays primary, so taint asks via it and
        # clean Full Auto is unchanged. No always-ask.
        found |= {"send", "delete"}
        return tuple(category for category in CATEGORIES if category in found), "run_commands"
    return tuple(category for category in CATEGORIES if category in found), risk or own


def action_categories(
    tool: str, target: ToolTarget, tainted: bool
) -> tuple[tuple[CategoryId, ...], CategoryId | None, bool]:
    """The categories, the primary one, and whether the call is forced to ask.

    A forced-Ask tool with no category still reaches the card under Memory.
    """
    categories, primary = applicable_categories(tool, target, tainted)
    forced = always_asks(tool, target) or asks_when_tainted(tool, tainted)
    if primary is None and forced:
        return ("memory",), "memory", forced
    return categories, primary, forced


def never_ask_floor(
    tool: str, target: ToolTarget, tainted: bool, categories: tuple[CategoryId, ...]
) -> bool:
    """Whether the call asks even while Never ask is on (task 830).

    The mode only turns an Ask from the policy or Ask Risky into Allow.
    Every ask that holds in every mode, Full Auto included, stays: the
    forced asks (``always_asks``: card fills, login creation, clipboard
    reads, IDENTITY.md and SOUL.md writes, uploads, extensions, schedules,
    Mail and Messages), the tool-level taint ask and a category's taint ask.
    The words asking for these may come from a hostile page.
    """
    return (
        always_asks(tool, target)
        or asks_when_tainted(tool, tainted)
        or any(taint_asks(category, tainted) for category in categories)
    )


def never_asks(tool: str) -> bool:
    """``memory_recall`` reads the owner's own past chats: a Memory
    Block refuses it, but an Ask never turns the read into a card."""
    return tool == "memory_recall"


def refuses_instead_of_asking(tool: str) -> bool:
    """``present_items`` checks the gate per fetched host, but a card
    picture never prompts (task 626 review): under an Ask the fetch is
    refused and the card shows without a picture, as under a Block.
    Only an Allow (or an Inherit that allows) fetches."""
    return tool == "present_items"


def always_asks(tool: str, target: ToolTarget) -> bool:
    """An IDENTITY.md or SOUL.md write asks in every mode, Full Auto included (owner
    decision 2026-12-11). A Block still refuses it; an Allow or the mode
    cannot relax it below Ask. So does giving a page a file the run did
    not download itself (task 327): the upload happens after the run read
    a web page, so the instruction may have come from the page, and a file
    that leaves the Mac cannot be taken back. A download given to a
    different origin than it came from, or one whose origin is
    unknown, is the same case (task 398): the page asking for it may be
    another site harvesting a file from a signed-in one. Both reach the
    gate as ``upload``; only a download going back to its own origin
    reaches it as ``upload_run_file``. The Mail and Messages tools ask
    until taint lands (``asks_until_taint``), and so does a desktop look,
    search or act aimed at the Mail or Messages app
    (``_SCREEN_MAIL_BUNDLES``), which shows the same strangers' words."""
    if tool == "memory_write" and target.name in ("identity", "soul"):
        return True
    if tool == "fill_secret" and target.fill_kind == "card":
        return True  # every card fill asks, Full Auto included (311)
    if tool == "fill_secret" and target.fill_first_for_host:
        return True  # first address/personal_info fill per host asks (376)
    if tool == "browser_create_login":
        # A made login writes the owner's vault and types a password into a
        # page: it asks in every mode, Full Auto included (task 634).
        return True
    if tool == "desktop_clipboard_read":
        # The clipboard may hold anything the owner copied, a password
        # included: every read asks, Full Auto included (task 631).
        return True
    if asks_until_taint(tool):
        return True
    if tool in ("desktop_look", "desktop_search", "desktop_act", "desktop_point") and (
        (target.app_bundle_id or "").casefold() in _SCREEN_MAIL_BUNDLES
    ):
        return True
    # Task 326: no taint yet (task 319), so every chat counts as tainted.
    if tool in ("schedule_create", "schedule_delete"):
        return True
    if tool in CALENDAR_WRITES:
        # A calendar write after the chat read untrusted text asks in every
        # mode, Full Auto included (lead decision on review-429): the words
        # asking for it may be someone else's. A Block still refuses it.
        return target.tainted
    if tool == "shell_run":
        # osascript always asks; taint goes through the Run commands policy.
        return "always_ask" in target.shell_kinds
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
