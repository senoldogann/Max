"""Which tools taint a conversation, and what asks while it is tainted (task 319)."""

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.taint import CONDITIONAL_TAINT, TOOL_TRUST, asks_when_tainted, taints_conversation


def test_every_registered_shell_tool_is_explicitly_untrusted() -> None:
    """Task 687 relies on the persisted taint before each shell handler."""
    names = {tool for tool in TOOL_TRUST if tool.startswith("shell_")}
    assert names == {"shell_run", "shell_poll", "shell_kill"}
    assert all(TOOL_TRUST[name] == "untrusted" and taints_conversation(name) for name in names)


@pytest.mark.parametrize(
    "tool",
    [
        "browser_navigate",
        "browser_look",
        "browser_act",
        "browser_screenshot",
        "web_search",
        "web_fetch",
        # A video's captions are the video owner's words (task 331).
        "watch_video",
        "desktop_look",
        # It returns the app's view after its steps, the same text as a look.
        "desktop_act",
        "browser_find",
        "browser_check",
        "browser_upload",
        "calendar_events",
        "reminders_list",
        "contacts_lookup",
    ],
)
def test_untrusted_sources_taint(tool: str) -> None:
    assert taints_conversation(tool)


@pytest.mark.parametrize(
    "tool",
    [
        "memory_append",
        "memory_write",
        "goal_list",
        "goal_create",
        "goal_update_progress",
        "schedule_list",
        "schedule_create",
        "present_items",
        "ask_owner",
        # The run's own drawing, rendered offline (task 331).
        "generate_image",
    ],
)
def test_owner_and_action_tools_do_not_taint(tool: str) -> None:
    assert TOOL_TRUST[tool] == "trusted"
    assert not taints_conversation(tool)


def test_memory_recall_is_conditional_not_trusted() -> None:
    # It taints only from a tainted hit, by its handler's own rule.
    assert TOOL_TRUST["memory_recall"] == "conditional"
    assert not taints_conversation("memory_recall")
    assert "memory_recall" in CONDITIONAL_TAINT


@pytest.mark.parametrize(
    "tool", ["memory_read", "question_block", "browser", "browser_open", "shell_teleport"]
)
def test_an_unknown_tool_counts_as_untrusted(tool: str) -> None:
    # Review of task 319: no denylist to fall through; a tool nobody
    # classified taints until someone classifies it.
    assert tool not in TOOL_TRUST
    assert taints_conversation(tool)


@pytest.mark.parametrize(
    "tool",
    [
        "memory_append",
        "memory_write",
        "goal_create",
        "goal_update_progress",
        "schedule_create",
        "desktop_act",
    ],
)
def test_writes_and_desktop_input_ask_only_while_tainted(tool: str) -> None:
    assert asks_when_tainted(tool, True)
    assert not asks_when_tainted(tool, False)


@pytest.mark.parametrize(
    "tool", ["memory_recall", "browser_open", "desktop_look", "goal_list", "schedule_list"]
)
def test_other_tools_never_ask_for_taint(tool: str) -> None:
    assert not asks_when_tainted(tool, True)


def test_the_latch_only_sets_and_is_not_identity() -> None:
    taint = ConversationTaint(False)
    assert not taint.is_set()
    taint.mark()
    taint.mark()
    assert taint.is_set()
    clean = RunContext("run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    assert RunContext("run", "full_auto", None, "fixture-chat", taint) == clean


def test_the_latch_knows_whether_the_flag_is_stored() -> None:
    # A run that starts tainted read the stored flag: marking it writes
    # nothing again (task 319 review).
    assert ConversationTaint(True).is_stored()
    fresh = ConversationTaint(False)
    assert not fresh.is_stored()
    fresh.mark()
    assert fresh.is_set() and not fresh.is_stored()
    fresh.mark_stored()
    assert fresh.is_stored()
