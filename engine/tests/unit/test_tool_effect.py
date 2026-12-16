"""Task 333: the read-only/outward classifier a resume decision rests on.

Unknown tools and risky categories must classify outward: a scheduled retry
may only repeat a run whose every call is known read-only.
"""

import pytest

from maxd.agent.tool_effect import tool_effect


@pytest.mark.parametrize(
    "name",
    [
        "web_search",
        "browser_look",
        "browser_find",
        "browser_screenshot",
        "desktop_look",
        "goal_list",
        "schedule_list",
        "memory_recall",
        "calendar_events",
        "reminders_list",
        # Task 626 review: the picture fetch is gate-checked and
        # https-only, so present_items does not stop a scheduled
        # run's one automatic retry (task 491).
        "present_items",
    ],
)
def test_read_only_tools(name: str) -> None:
    assert tool_effect(name) == "read_only"


@pytest.mark.parametrize(
    "name",
    [
        "browser_navigate",
        "browser_act",
        "browser_upload",
        "desktop_act",
        "goal_create",
        "goal_update_progress",
        "schedule_create",
        "memory_write",
        "memory_append",
        "calendar_create_event",
        "reminders_create",
        "run_commands",
        "send_message",
        "delete_file",
        "make_payment",
        "some_future_tool",
        "",
    ],
)
def test_outward_and_unknown_tools(name: str) -> None:
    assert tool_effect(name) == "outward"


@pytest.mark.parametrize("category", ["payment", "send", "delete", "system_settings"])
def test_a_risky_category_is_outward_whatever_the_name(category: str) -> None:
    assert tool_effect("browser_look", category) == "outward"
    assert tool_effect("memory_recall", category) == "outward"


@pytest.mark.parametrize(
    ("name", "category"),
    [
        ("browser_look", "web_browsing"),
        ("desktop_look", "desktop_control"),
        ("memory_recall", "memory"),
        ("browser_act", "web_browsing"),
        ("desktop_act", "desktop_control"),
        ("memory_write", "memory"),
    ],
)
def test_a_surface_category_leaves_the_name_to_decide(name: str, category: str) -> None:
    expected = "read_only" if name.endswith(("look", "recall")) else "outward"
    assert tool_effect(name, category) == expected


@pytest.mark.parametrize("name", ["browser_check", "web_fetch"])
def test_tools_that_can_act_are_outward(name: str) -> None:
    """review-491-r1 finding 5: ``browser_check`` presses a human check and a
    ``web_fetch`` GET can commit (a confirm link), so a retry must not repeat them."""
    assert tool_effect(name) == "outward"


def test_flight_search_is_read_only() -> None:
    """Found in review-563 (task 616): flight_search only reads Kiwi.com's public
    quotes but was in neither set, so a cut-off run that only searched flights
    counted as outward and was never retried on its own."""
    assert tool_effect("flight_search", "web_browsing") == "read_only"
