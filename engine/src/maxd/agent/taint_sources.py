"""The one registry of where untrusted text enters a conversation.

``TAINT_SOURCES`` names every tool whose result carries words Max and
the owner did not write: a page, an app's screen, a calendar invite, a
mail, a command's output, or an earlier chat that may hold them.
Conversation taint (task 319) marks the conversation for exactly these
names before the model reads the result; until it lands, the registry
is the contract, and a test fails when a served tool is in neither set below.

``OWN_TEXT_TOOLS`` are the tools whose result is the engine's own words
or the owner's: a status line, the owner's answer, a stored goal.

``UNTRUSTED_ITEM_TYPES`` are the message items the engine posts by
itself whose card fields hold a stranger's words (a reply's sender and
subject). Their message text is fixed words; only the card shows the
stranger's words, and a card never reaches the model.
"""

#: Tools whose result holds outside words (hands.md, "Sources").
TAINT_SOURCES: frozenset[str] = frozenset(
    {
        "browser_act",
        "browser_action_run",
        "browser_action_save",
        "browser_check",
        "browser_console",
        "browser_extension_list",
        "browser_extension_load",
        "browser_extension_remove",
        "browser_extract",
        "browser_find",
        "browser_look",
        "browser_navigate",
        "browser_network",
        "browser_screenshot",
        "browser_upload",
        "web_fetch",
        # A video's captions are its owner's words (task 331).
        "watch_video",
        # Max's own search now (task 351); its results are a page's words.
        "web_search",
        "desktop_look",
        "desktop_act",
        "calendar_events",
        "reminders_list",
        "memory_recall",
        "mail_search",
        "mail_read",
        # A command's output is whatever the program printed: a file, a
        # download, a server's reply (task 321). A kill returns the job's
        # last output too.
        "shell_run",
        "shell_poll",
        "shell_kill",
    }
)

#: Tools whose result is the engine's or the owner's own words.
OWN_TEXT_TOOLS: frozenset[str] = frozenset(
    {
        "ask_owner",
        "fill_secret",
        # A drawn picture is the engine's own output, not a stranger's words.
        "generate_image",
        "goal_create",
        "goal_list",
        "goal_update_progress",
        "mail_draft",
        "memory_append",
        "memory_edit",
        "memory_write",
        "present_items",
        "present_page",
        "request_secret",
        "schedule_create",
        "schedule_list",
        "vault_list",
    }
)

#: Engine-posted item types whose card fields hold a stranger's words.
UNTRUSTED_ITEM_TYPES: frozenset[str] = frozenset({"mail_reply"})


def is_taint_source(tool: str) -> bool:
    """Whether ``tool``'s result brings untrusted text into the conversation."""
    return tool in TAINT_SOURCES


def taints_conversation(tool: str) -> bool:
    """The name task 331's call sites use; both read the one registry.

    Every ``browser_*`` tool taints, so a tool added later taints even
    before the registry lists it by name.
    """
    return tool.startswith("browser_") or is_taint_source(tool)
