"""Unit tests for the tool-to-action-kind map.

The map is closed: every tool spec the engine registers has to name a
kind, so a new tool cannot reach the activity feed as a raw id. The test
reads the spec names out of the tool modules instead of building the real
registries, which need a browser, a Mac and a database.
"""

import re
from pathlib import Path

import pytest

from maxd.activity import TOOL_ACTION_KINDS, action_kind, action_kinds, unmapped_tools

#: The tools the engine registers today, so a scan that silently finds
#: nothing (a renamed helper, a moved module) fails here instead.
EXPECTED_TOOLS = {
    "browser_navigate",
    "browser_look",
    "browser_find",
    "browser_act",
    "browser_action_save",
    "browser_action_run",
    "browser_check",
    "browser_screenshot",
    "browser_upload",
    "vault_list",
    "fill_secret",
    "browser_extension_load",
    "browser_extension_list",
    "browser_extension_remove",
    "browser_console",
    "browser_network",
    "browser_extract",
    "browser_history",
    "browser_links",
    "browser_viewport",
    "browser_tabs",
    "browser_wait_text",
    "browser_create_login",
    "safari_open",
    "safari_read",
    "safari_act",
    "desktop_look",
    "desktop_search",
    "desktop_act",
    "desktop_apps",
    "goal_list",
    "goal_create",
    "goal_update_progress",
    "schedule_list",
    "schedule_create",
    "schedule_delete",
    "memory_recall",
    "memory_write",
    "memory_append",
    "memory_edit",
    "present_items",
    "present_page",
    "ask_owner",
    "calendar_events",
    "reminders_list",
    "messages_read",
    "messages_send",
    "one_time_code",
    "web_fetch",
    "flight_search",
    "find_help",
    "shell_run",
    "shell_poll",
    "shell_kill",
    "watch_video",
    "generate_image",
    "request_secret",
}

#: A tool is declared through the ``_spec`` helper or ``ToolSpec`` directly.
_SPEC = re.compile(r'(?:_spec|ToolSpec)\(\s*"([a-z][a-z_0-9]*)"')


def _registered_tool_names() -> set[str]:
    """Every tool name a ``_spec(...)`` or ``ToolSpec(...)`` call declares."""
    tools_dir = Path(__file__).parents[3] / "src" / "maxd" / "agent" / "tools"
    names: set[str] = set()
    for path in sorted(tools_dir.glob("*.py")):
        names.update(_SPEC.findall(path.read_text(encoding="utf-8")))
    return names


def test_the_scan_finds_every_registered_tool() -> None:
    assert _registered_tool_names() == EXPECTED_TOOLS


def test_every_registered_tool_has_an_action_kind() -> None:
    assert unmapped_tools(_registered_tool_names()) == set()


#: Tools a provider brings itself, named by its parser: the Claude CLI's
#: search. Its sub-agent start (``subagent``) is no action of its own (task 547).
PROVIDER_TOOLS = {"web_search"}


def test_the_map_names_only_registered_and_provider_tools() -> None:
    assert set(TOOL_ACTION_KINDS) == EXPECTED_TOOLS | PROVIDER_TOOLS


def test_a_web_search_reads_as_searching_the_web() -> None:
    assert action_kinds(["web_search", "browser_navigate"]) == ("browsed_web",)


def test_tool_help_does_not_claim_max_used_an_app_or_browsed() -> None:
    assert action_kinds(["find_help", "desktop_look"]) == ("used_mac",)
    assert action_kinds(["find_help"]) == ("replied",)


def test_a_tool_without_a_kind_raises() -> None:
    assert unmapped_tools({"browser_navigate", "teleport"}) == {"teleport"}
    with pytest.raises(KeyError):
        action_kind("teleport")


def test_showing_cards_or_a_question_reads_as_a_reply() -> None:
    assert action_kinds(["present_items"]) == ("replied",)
    assert action_kinds(["ask_owner"]) == ("replied",)
    assert action_kinds(["web_search", "present_items"]) == ("browsed_web", "replied")


def test_kinds_keep_the_first_use_order_without_repeats() -> None:
    assert action_kinds(["goal_list", "browser_navigate", "browser_look"]) == (
        "read_goals",
        "browsed_web",
    )
    assert action_kinds(["desktop_act", "memory_append", "desktop_look"]) == (
        "used_mac",
        "updated_memory",
    )


def test_a_run_without_tools_replied() -> None:
    assert action_kinds([]) == ("replied",)
