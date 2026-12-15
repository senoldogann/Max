"""Conversation taint: which tools bring untrusted text into a conversation.

A conversation is tainted once text that someone other than the owner could
have written has entered it (docs/architecture/hands.md, task 319). Taint
lives on the conversation, not the run, because every turn replays the
history. It never clears inside a conversation.

These are pure rules; the store and the tool wrapper apply them.
"""

from typing import Literal

type ToolTrust = Literal["trusted", "untrusted", "conditional"]

#: Every registered tool, classified explicitly (task 319 review): a tool
#: whose result can carry text someone other than the owner wrote is
#: untrusted, and its result taints the conversation it enters. A tool
#: with no entry here counts as untrusted, so a new tool taints until
#: someone classifies it; a test walks the real registry main.py builds
#: and fails when a registered tool has no entry.
#:
#: ``web_search`` is not a Max tool (the provider's CLI runs it, and the
#: run stream is where Max sees it), but it is classified here too so the
#: stream path reads the same table. A conditional tool is not marked by
#: the wrapper; it marks before its result returns, by its own rule (see
#: ``CONDITIONAL_TAINT``).
TOOL_TRUST: dict[str, ToolTrust] = {
    # A page, a search result or another app's window: other people's words.
    "browser_navigate": "untrusted",
    "browser_look": "untrusted",
    "browser_find": "untrusted",
    "browser_act": "untrusted",
    "browser_check": "untrusted",
    "browser_upload": "untrusted",
    "browser_screenshot": "untrusted",
    "web_search": "untrusted",
    # The text of any page or PDF on the web, read without a browser.
    "web_fetch": "untrusted",
    "desktop_look": "untrusted",
    # It returns the app's view after its steps, the same text as a look.
    "desktop_act": "untrusted",
    # Their results may carry other people's words (an invite's title, a
    # shared reminder), as their own descriptions say.
    "calendar_events": "untrusted",
    "reminders_list": "untrusted",
    # The owner's own stored rows and write confirmations. A goal or
    # schedule written while tainted was approved by the owner on a card
    # showing its full text, so reading it back does not taint.
    "goal_list": "trusted",
    "goal_create": "trusted",
    "goal_update_progress": "trusted",
    "schedule_list": "trusted",
    "schedule_create": "trusted",
    "memory_write": "trusted",
    "memory_append": "trusted",
    "memory_recall": "conditional",
    "present_items": "trusted",
    # A file outside the Max workspace may hold anyone's words (a download,
    # a mail attachment); a workspace file is Max's own work unless a
    # tainted conversation wrote it (maxd.store.file_taint).
    "file_read": "conditional",
    "file_list": "conditional",
    # An edit's result ("not found", ambiguous line numbers) and an undo's
    # tell whether a text is in a file, so outside they taint like a read.
    "file_edit": "conditional",
    "file_undo": "conditional",
    # Return paths and counts only, never a file's text.
    "file_write": "trusted",
    "file_trash": "trusted",
    # A Word, Excel or PowerPoint file outside the workspace may hold anyone's
    # words; a create or an edit returns paths and counts only (task 616).
    "office_read": "conditional",
    "office_create": "trusted",
    "office_edit": "trusted",
}

#: The conditional tools, each with its rule and the test that pins it.
#: A registry test fails when a conditional tool is missing here or its
#: named test does not exist, so conditional cannot park a tool.
CONDITIONAL_TAINT: dict[str, tuple[str, str]] = {
    "memory_recall": (
        "marks when a hit comes from a tainted conversation",
        "test_recall_from_a_tainted_chat_taints_this_one",
    ),
    "file_read": (
        "marks when the file is outside the Max workspace, or a tainted chat wrote it",
        "test_a_read_outside_the_workspace_taints",
    ),
    "file_list": (
        "marks when the folder is outside the Max workspace, or lists a marked file",
        "test_a_list_outside_the_workspace_taints",
    ),
    "file_edit": (
        "marks when the file is outside the Max workspace, or a tainted chat wrote it",
        "test_an_edit_or_undo_outside_the_workspace_taints",
    ),
    "file_undo": (
        "marks when the file is outside the Max workspace, or a tainted chat wrote it",
        "test_an_edit_or_undo_outside_the_workspace_taints",
    ),
    "office_read": (
        "marks when the file is outside the Max workspace, or a tainted chat wrote it",
        "test_an_office_read_outside_the_workspace_taints",
    ),
}

#: What a tainted write that does not fit the approval card reads back:
#: the owner must see the whole stored text, so it is refused before
#: the gate rather than shown cut (lead decision, task 319).
TAINTED_CARD_REFUSAL = (
    "This conversation has read outside content, so the owner must be able to "
    "read the whole text on the approval card before it is saved. Nothing was "
    "saved. Keep each field to at most 280 characters of plain text on "
    "one line, with single spaces between words and nothing at either "
    "end, and no hidden or control characters (write an emoji without a "
    "variation selector), or tell the owner to ask for this in a new "
    "conversation."
)

#: Tools that ask the owner while the conversation is tainted, in every
#: approval mode: an injected page must not write itself into memory, a
#: goal or a schedule (a schedule prompt is a standing instruction).
_ASK_WHEN_TAINTED: frozenset[str] = frozenset(
    {
        "memory_append",
        "memory_write",
        "goal_create",
        "goal_update_progress",
        "schedule_create",
    }
)


def taints_conversation(tool: str) -> bool:
    """Whether a result of ``tool`` taints the conversation it enters.

    An unknown tool counts as untrusted.
    """
    return TOOL_TRUST.get(tool, "untrusted") == "untrusted"


def asks_when_tainted(tool: str, tainted: bool) -> bool:
    """Whether ``tool`` must ask the owner because the conversation is tainted.

    An Allow or Full Auto cannot relax this below Ask; a Block still refuses.
    """
    return tainted and tool in _ASK_WHEN_TAINTED
