"""Which tools taint a conversation, and what asks while it is tainted (task 319)."""

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.taint import asks_when_tainted, taints_conversation


@pytest.mark.parametrize(
    "tool",
    [
        "browser_navigate",
        "browser_look",
        "browser_act",
        "browser_screenshot",
        "web_search",
        "desktop_look",
        # It returns the app's view after its steps, the same text as a look.
        "desktop_act",
    ],
)
def test_untrusted_sources_taint(tool: str) -> None:
    assert taints_conversation(tool)


@pytest.mark.parametrize(
    "tool",
    [
        "memory_append",
        "memory_write",
        "memory_read",
        "memory_recall",
        "goal_list",
        "present_items",
        "ask_owner",
        "browser",
        "web_fetch",
    ],
)
def test_owner_and_action_tools_do_not_taint(tool: str) -> None:
    assert not taints_conversation(tool)


@pytest.mark.parametrize("tool", ["memory_append", "memory_write"])
def test_memory_writes_ask_only_while_tainted(tool: str) -> None:
    assert asks_when_tainted(tool, True)
    assert not asks_when_tainted(tool, False)


@pytest.mark.parametrize("tool", ["memory_recall", "browser_open", "desktop_act", "goal_update"])
def test_other_tools_never_ask_for_taint(tool: str) -> None:
    assert not asks_when_tainted(tool, True)


def test_the_latch_only_sets_and_is_not_identity() -> None:
    taint = ConversationTaint(False)
    assert not taint.is_set()
    taint.mark()
    taint.mark()
    assert taint.is_set()
    clean = RunContext("run", "full_auto", None, ConversationTaint(False))
    assert RunContext("run", "full_auto", None, taint) == clean
