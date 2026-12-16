"""Map the engine's tool ids to the closed set of action kinds.

An activity row tells the owner what Max did in words, never in code: no
tool id reaches the screen. The engine names the kind and each app formats
it from its own catalog, so a Turkish row shows a Turkish sentence.

The set is closed on purpose. A tool with no kind is a bug, not a
fallback: ``test_actions`` reads every tool spec the engine registers and
fails on the unmapped one, so a new tool has to choose its words.
"""

from collections.abc import Iterable
from typing import Literal

from maxd.store.runs import RunEvent

#: What an activity row can say Max did. The apps localize each kind.
ActivityActionKind = Literal[
    "browsed_web",
    "used_mac",
    "read_goals",
    "updated_goals",
    "read_memory",
    "updated_memory",
    # Named by task 539's apps; no tool maps to it, since a sub-agent start
    # is no action of its own (``NON_ACTION_TOOLS``) and a row counts it in
    # ``subagents`` instead (task 547).
    "started_subagent",
    "replied",
]

#: Every tool the engine registers, mapped to the words the owner reads.
#: ``web_search`` is Max's own search tool (task 351), not the Claude CLI's; a
#: search reads "Searched the web" in a row, like browsing, so it needs no new kind.
#: Sorted by tool name (a test keeps it so): a new tool adds its one line where it sorts.
TOOL_ACTION_KINDS: dict[str, ActivityActionKind] = {
    # A script drives the Mac's own apps (task 324), like the shell.
    "apple_script": "used_mac",
    # A question is part of the answer itself, like a card.
    "ask_owner": "replied",
    "browser_act": "browsed_web",
    "browser_action_run": "browsed_web",
    "browser_action_save": "browsed_web",
    "browser_check": "browsed_web",
    "browser_console": "browsed_web",
    "browser_create_login": "browsed_web",
    "browser_extension_list": "browsed_web",
    "browser_extension_load": "browsed_web",
    "browser_extension_remove": "browsed_web",
    "browser_extract": "browsed_web",
    "browser_find": "browsed_web",
    "browser_history": "browsed_web",
    "browser_links": "browsed_web",
    "browser_look": "browsed_web",
    "browser_navigate": "browsed_web",
    "browser_network": "browsed_web",
    "browser_screenshot": "browsed_web",
    "browser_tabs": "browsed_web",
    "browser_upload": "browsed_web",
    "browser_viewport": "browsed_web",
    "browser_wait_text": "browsed_web",
    "calendar_create_event": "used_mac",
    "calendar_events": "used_mac",
    "contacts_lookup": "used_mac",
    "desktop_act": "used_mac",
    "desktop_apps": "used_mac",
    "desktop_clipboard_read": "used_mac",
    "desktop_clipboard_write": "used_mac",
    "desktop_look": "used_mac",
    "desktop_point": "used_mac",
    "desktop_search": "used_mac",
    # Files are the owner's Mac too; the apps need no new words for them (task 322).
    "file_edit": "used_mac",
    "file_list": "used_mac",
    "file_read": "used_mac",
    "file_trash": "used_mac",
    "file_undo": "used_mac",
    "file_write": "used_mac",
    "fill_secret": "browsed_web",
    # Looking up a tool description is not an owner-visible action.
    "find_help": "replied",
    # Kiwi.com's flight search reads the web like a search (task 616).
    "flight_search": "browsed_web",
    # A drawn picture is attached to the reply itself, like a card.
    "generate_image": "replied",
    "goal_create": "updated_goals",
    "goal_list": "read_goals",
    "goal_update_progress": "updated_goals",
    # Imported Chrome history reads as browsing (task 679).
    "history_search": "browsed_web",
    "mail_draft": "used_mac",
    "mail_read": "used_mac",
    "mail_search": "used_mac",
    "memory_append": "updated_memory",
    "memory_edit": "updated_memory",
    "memory_recall": "read_memory",
    "memory_write": "updated_memory",
    # Messages are the Mac's own app, read and sent through it (task 611).
    "message_draft": "used_mac",
    "messages_read": "used_mac",
    "messages_send": "used_mac",
    "office_file": "used_mac",
    "one_time_code": "used_mac",
    # Cards and a question are part of the answer itself, so a run that
    # shows them replied.
    "present_items": "replied",
    "present_page": "replied",
    "reminders_create": "used_mac",
    "reminders_list": "used_mac",
    "request_owner_help": "replied",
    # The secret card is part of the answer itself, like the question.
    "request_secret": "replied",
    # The owner's own Safari reads and acts like a browser (task 634).
    "safari_act": "browsed_web",
    "safari_open": "browsed_web",
    "safari_read": "browsed_web",
    "schedule_create": "updated_goals",
    "schedule_delete": "updated_goals",
    "schedule_list": "read_goals",
    # Shell work reads as using the Mac until the apps grow a dedicated
    # kind with its own catalog words (task 321).
    "shell_kill": "used_mac",
    "shell_poll": "used_mac",
    "shell_run": "used_mac",
    "vault_list": "browsed_web",
    # Reading a video's captions is reading the web, like web_fetch.
    "watch_video": "browsed_web",
    "web_fetch": "browsed_web",
    "web_search": "browsed_web",
}


#: Tools that are no action of their own: a sub-agent start (task 547), whose
#: work the row already shows through the tools the sub-agent used.
NON_ACTION_TOOLS = frozenset({"subagent", "find_help"})


def action_kind(tool_name: str) -> ActivityActionKind:
    """The action kind of one tool; a tool with no kind raises ``KeyError``."""
    return TOOL_ACTION_KINDS[tool_name]


def unmapped_tools(tool_names: Iterable[str]) -> set[str]:
    """The tools that have no action kind yet, for the test that keeps it closed."""
    return {name for name in tool_names if name not in TOOL_ACTION_KINDS}


def action_kinds(tool_names: Iterable[str]) -> tuple[ActivityActionKind, ...]:
    """The row's action kinds, first use first and each once.

    A run that ran no tool answered the owner, so it reports ``replied``. A stored name
    with no kind (a tool Max never offered) is skipped, never raised on: one such row
    must not fail the whole feed (found in review 529 r1).
    """
    kinds: list[ActivityActionKind] = []
    for name in tool_names:
        kind = None if name in NON_ACTION_TOOLS else TOOL_ACTION_KINDS.get(name)
        if kind is not None and kind not in kinds:
            kinds.append(kind)
    return tuple(kinds) if kinds else ("replied",)


def tool_names(events: Iterable[RunEvent]) -> list[str]:
    """The distinct tools a run called, in first-call order."""
    names: list[str] = []
    for event in events:
        if event.type != "tool_call":
            continue
        name = event.data.get("name")
        # A sub-agent start is no tool of its own (task 547); its tools are.
        if isinstance(name, str) and name and name not in names and name not in NON_ACTION_TOOLS:
            names.append(name)
    return names


def subagent_count(events: Iterable[RunEvent]) -> int:
    """How many sub-agents a run started (task 547): its ``subagent`` tool calls."""
    return sum(
        event.type == "tool_call" and event.data.get("name") == "subagent" for event in events
    )
