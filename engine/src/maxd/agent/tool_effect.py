"""Whether a tool call only reads, or reaches outward (task 333).

A pure classifier over the tool name and its approval category, used to
decide whether a cut-off run may repeat on its own: a scheduled retry is
automatic only when every call the run made is known read-only, and a
resume note warns about every outward call as one that may already have
happened. Anything unknown is outward, so a new tool is never repeated
unattended until someone classifies it here.
"""

from typing import Literal

type ToolEffect = Literal["read_only", "outward"]

#: Calls that change nothing outside the run, so repeating them is safe.
#: ``flight_search`` only reads Kiwi.com's public quotes (task 616).
READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {
        "web_search",
        "find_help",
        "flight_search",
        "browser_look",
        "browser_find",
        "browser_screenshot",
        "desktop_look",
        "desktop_search",
        "desktop_point",
        "goal_list",
        "schedule_list",
        "memory_recall",
        "history_search",
        "calendar_events",
        "reminders_list",
        # ``present_items`` only puts cards on the reply; its picture
        # fetch is gate-checked per host and https-only (task 626
        # review), so a cut-off scheduled run keeps its one automatic
        # retry (task 491). Under Allow that plain GET may still
        # commit a one-time link (unsubscribe/confirm) with no resume
        # note warning of it — a conscious trade-off.
        "present_items",
    }
)

#: Calls known to change state. ``browser_navigate`` and ``web_fetch`` are
#: here because a plain GET can commit (an unsubscribe or confirm link), and
#: ``browser_check`` presses a human check like a person; the rest write,
#: send, create or act on the Mac. Names with no tool yet (``run_commands``,
#: the planned shell) are listed so they classify outward the day they land.
OUTWARD_TOOLS: frozenset[str] = frozenset(
    {
        "browser_navigate",
        "web_fetch",
        "browser_check",
        "browser_act",
        "browser_upload",
        "desktop_act",
        "goal_create",
        "goal_update_progress",
        "schedule_create",
        "schedule_delete",
        "memory_write",
        "memory_append",
        "calendar_create_event",
        "reminders_create",
        "apple_script",
        "run_commands",
    }
)

#: Approval categories that are outward whatever tool carried them. The
#: surface categories (``web_browsing``, ``desktop_control``, ``memory``)
#: cover reads and writes alike, so there the tool name decides.
RISKY_CATEGORIES: frozenset[str] = frozenset({"payment", "send", "delete", "system_settings"})


def tool_effect(name: str, category: str | None = None) -> ToolEffect:
    """Classify one call; unsure means outward."""
    if category in RISKY_CATEGORIES:
        return "outward"
    if name in READ_ONLY_TOOLS:
        return "read_only"
    return "outward"
