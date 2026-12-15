"""Which tools taint a conversation, and what asks while it is tainted (task 319)."""

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.taint import (
    CONDITIONAL_TAINT,
    TOOL_TRUST,
    asks_until_taint,
    asks_when_tainted,
    note_untrusted_read,
    taints_conversation,
)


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
    ["memory_append", "memory_write", "goal_create", "goal_update_progress", "schedule_create"],
)
def test_persistent_writes_ask_only_while_tainted(tool: str) -> None:
    assert asks_when_tainted(tool, True)
    assert not asks_when_tainted(tool, False)


@pytest.mark.parametrize(
    "tool", ["memory_recall", "browser_open", "desktop_act", "goal_list", "schedule_list"]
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


def test_a_messages_read_taints_through_the_seam() -> None:
    """Found merging main's iMessage tools (task 611) into task 319: their
    taint seam was a no-op, so a chat that read other people's messages
    stayed untainted. The seam now sets the run's latch, and the wrapper
    stores the flag because both reads are untrusted."""
    run = RunContext("run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    note_untrusted_read(run, "messages_read")
    assert run.taint.is_set()
    assert taints_conversation("messages_read")
    assert taints_conversation("one_time_code")
    assert taints_conversation("desktop_search")
    assert not taints_conversation("messages_send")
    # The Messages tools keep asking in every mode (task 611).
    assert all(
        asks_until_taint(tool) for tool in ("messages_read", "messages_send", "one_time_code")
    )
