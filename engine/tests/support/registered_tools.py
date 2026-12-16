"""The tools the engine registers, read straight from the tool modules.

``test_actions`` and ``test_tool_steps`` both close their tables over this
list (task 648): a new tool adds its one line here where it sorts, instead
of a line in each test. The scan reads the spec names out of the tool
modules rather than building the real registries, which need a browser, a
Mac and a database.
"""

import re
from pathlib import Path

#: The tools the engine registers today, sorted by name, so a scan that
#: silently finds nothing (a renamed helper, a moved module) fails instead
#: of passing empty.
REGISTERED_TOOLS: tuple[str, ...] = (
    "apple_script",
    "ask_owner",
    "browser_act",
    "browser_action_run",
    "browser_action_save",
    "browser_check",
    "browser_console",
    "browser_create_login",
    "browser_extension_list",
    "browser_extension_load",
    "browser_extension_remove",
    "browser_extract",
    "browser_find",
    "browser_history",
    "browser_links",
    "browser_look",
    "browser_navigate",
    "browser_network",
    "browser_screenshot",
    "browser_tabs",
    "browser_upload",
    "browser_viewport",
    "browser_wait_text",
    "calendar_create_event",
    "calendar_events",
    "contacts_lookup",
    "desktop_act",
    "desktop_apps",
    "desktop_clipboard_read",
    "desktop_clipboard_write",
    "desktop_look",
    "desktop_point",
    "desktop_search",
    "file_edit",
    "file_list",
    "file_read",
    "file_trash",
    "file_undo",
    "file_write",
    "fill_secret",
    "find_help",
    "flight_search",
    "generate_image",
    "goal_create",
    "goal_list",
    "goal_update_progress",
    "history_search",
    "mail_draft",
    "mail_read",
    "mail_search",
    "memory_append",
    "memory_edit",
    "memory_recall",
    "memory_write",
    "message_draft",
    "messages_read",
    "messages_send",
    "office_file",
    "one_time_code",
    "present_items",
    "present_page",
    "reminders_create",
    "reminders_list",
    "request_owner_help",
    "request_secret",
    "safari_act",
    "safari_open",
    "safari_read",
    "schedule_create",
    "schedule_delete",
    "schedule_list",
    "shell_kill",
    "shell_poll",
    "shell_run",
    "vault_list",
    "watch_video",
    "web_fetch",
)

#: A tool is declared through the ``_spec`` helper or ``ToolSpec`` directly.
_SPEC = re.compile(r'(?:_spec|ToolSpec)\(\s*"([a-z][a-z_0-9]*)"')


def registered_tool_names() -> set[str]:
    """Every tool name a ``_spec(...)`` or ``ToolSpec(...)`` call declares."""
    tools_dir = Path(__file__).parents[2] / "src" / "maxd" / "agent" / "tools"
    names: set[str] = set()
    for path in sorted(tools_dir.glob("*.py")):
        names.update(_SPEC.findall(path.read_text(encoding="utf-8")))
    return names
