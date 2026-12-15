"""Unit tests for the tool-to-action-kind map.

The map is closed: every tool spec the engine registers has to name a
kind, so a new tool cannot reach the activity feed as a raw id. The
registered names come from ``support.registered_tools``.
"""

import pytest

from maxd.activity import TOOL_ACTION_KINDS, action_kind, action_kinds, unmapped_tools
from support.registered_tools import REGISTERED_TOOLS, registered_tool_names

EXPECTED_TOOLS = set(REGISTERED_TOOLS)


def test_the_scan_finds_every_registered_tool() -> None:
    assert registered_tool_names() == EXPECTED_TOOLS


def test_every_registered_tool_has_an_action_kind() -> None:
    assert unmapped_tools(registered_tool_names()) == set()


def test_the_tables_stay_sorted_by_tool_name() -> None:
    """Task 648: a new tool adds one line where it sorts, so two tool PRs
    touch different lines instead of both appending at the end."""
    assert list(TOOL_ACTION_KINDS) == sorted(TOOL_ACTION_KINDS)
    assert list(REGISTERED_TOOLS) == sorted(REGISTERED_TOOLS)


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
