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
    "browser_console": "untrusted",
    "browser_extract": "untrusted",
    "browser_network": "untrusted",
    # Replay returns the page it acted on; saving names the fields a
    # page asked for. Both carry the page's words, like every browser_*.
    "browser_action_save": "untrusted",
    "browser_action_run": "untrusted",
    # Extension names come from their manifests, other people's words.
    "browser_extension_load": "untrusted",
    "browser_extension_list": "untrusted",
    "browser_extension_remove": "untrusted",
    # History and link rows, tab titles, the viewport's look and a text
    # wait all carry the page's own words.
    "browser_history": "untrusted",
    "browser_links": "untrusted",
    "browser_tabs": "untrusted",
    "browser_viewport": "untrusted",
    "browser_wait_text": "untrusted",
    "web_search": "untrusted",
    # The text of any page or PDF on the web, read without a browser.
    "web_fetch": "untrusted",
    # A video's captions are its owner's words (task 331); Kiwi.com's
    # quotes are another service's text (task 616).
    "watch_video": "untrusted",
    "flight_search": "untrusted",
    "desktop_look": "untrusted",
    "desktop_search": "untrusted",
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
    "schedule_delete": "trusted",
    "memory_write": "trusted",
    "memory_append": "trusted",
    "memory_edit": "trusted",
    "memory_recall": "conditional",
    "present_items": "trusted",
    # A page from Max's own workspace, like present_items: the result
    # names the page and its beside-files, nothing from outside.
    "present_page": "trusted",
    # The owner's own saved-login metadata, and a fill whose result is a
    # fixed outcome code: no page text and no secret value reaches the
    # model through either.
    "vault_list": "trusted",
    "fill_secret": "trusted",
    # The owner's own answer to a question the run asked; the question text
    # is the model's, derived from what the run already had.
    "ask_owner": "trusted",
    # The owner's own card outcome (saved, cancelled, expired); the value
    # never reaches the model, and the card itself is the owner's consent.
    "request_secret": "trusted",
    # Task 611: another person's words and codes read from Messages come
    # into the chat; a send's result is a fixed outcome.
    "messages_read": "untrusted",
    "one_time_code": "untrusted",
    "messages_send": "trusted",
    # The result is a picture's path and a fixed outcome line.
    "generate_image": "trusted",
    # The running apps' names with paths withheld (task 323); the owner's
    # own installed software, not text anyone wrote for the model.
    "desktop_apps": "trusted",
    # Task 321: shell output is not a taint source in the design
    # (docs/architecture/hands.md, Sources): a clean chat runs only
    # read-only commands without a card, in a sandbox, and every other
    # command asks first, so the owner decides what the output can carry.
    "shell_run": "trusted",
    "shell_poll": "trusted",
    "shell_kill": "trusted",
}

#: The conditional tools, each with its rule and the test that pins it.
#: A registry test fails when a conditional tool is missing here or its
#: named test does not exist, so conditional cannot park a tool.
CONDITIONAL_TAINT: dict[str, tuple[str, str]] = {
    "memory_recall": (
        "marks when a hit comes from a tainted conversation",
        "test_recall_from_a_tainted_chat_taints_this_one",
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
#: goal or a schedule (a schedule prompt is a standing instruction), and
#: it must not carry data out in a ``web_fetch`` address, whose path and
#: query the called server reads whole (task 358; the gate classifies a
#: tainted fetch as a send). For ``web_fetch`` the taint that counts is
#: the one from before the call: the fetch's own mark, landed before its
#: handler runs, must not make a clean conversation's first fetch ask.
_ASK_WHEN_TAINTED: frozenset[str] = frozenset(
    {
        "memory_append",
        "memory_edit",
        "memory_write",
        "goal_create",
        "goal_update_progress",
        "schedule_create",
        "web_fetch",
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


#: The Messages calls that ask in every mode, Full Auto included, and that
#: a Block still refuses (task 611, review 528 r1 M1): a chat can hold
#: someone else's words telling Max to send, and a read brings other
#: people's words and codes into it. Narrowing them to a tainted-chat rule
#: is a separate owner decision; until it is made they stay as strict as
#: they were before taint existed.
_ASK_IN_EVERY_MODE: frozenset[str] = frozenset({"messages_read", "messages_send", "one_time_code"})


def asks_in_every_mode(tool: str) -> bool:
    """Whether ``tool`` asks in every approval mode whatever the taint."""
    return tool in _ASK_IN_EVERY_MODE
