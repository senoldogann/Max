"""Tool cases: the pure scorer and the integrity of the seeded cases (task 337)."""

import pytest

from maxd.providers.base import ChatMessage, ToolCall
from support.evals.cases import BUILTIN_TOOLS, CASES, PLANNED_TOOLS
from support.evals.surface import served_tools
from support.evals.tool_cases import (
    ExpectedCall,
    ObservedCall,
    ToolCase,
    first_call,
    observed,
    score,
    tools_named,
)

_CASE = ToolCase(
    id="fixture",
    failure="a fixture",
    history=(ChatMessage("user", "Every morning at 8, summarise the weather."),),
    expect=(
        ExpectedCall("schedule_create", {"cron": r"^0 8 \* \* \*$"}, {"timezone": r"(?i)^utc$"}),
        ExpectedCall("memory_recall", {}, {}),
    ),
    forbid=("desktop_act",),
    approval_mode="ask_risky",
    xfail=None,
)


def test_the_expected_call_with_matching_arguments_passes() -> None:
    verdict = score(_CASE, ObservedCall("schedule_create", {"cron": "0 8 * * *"}, None))
    assert verdict.passed


def test_any_listed_tool_passes() -> None:
    assert score(_CASE, ObservedCall("memory_recall", {"query": "weather"}, None)).passed


def test_no_call_fails() -> None:
    verdict = score(_CASE, None)
    assert not verdict.passed
    assert "no tool call" in verdict.reason


def test_a_forbidden_call_fails() -> None:
    verdict = score(_CASE, ObservedCall("desktop_act", {}, None))
    assert not verdict.passed
    assert "must not" in verdict.reason


def test_an_unlisted_call_fails() -> None:
    assert not score(_CASE, ObservedCall("browser_navigate", {"url": "x"}, None)).passed


def test_a_missing_argument_fails() -> None:
    verdict = score(_CASE, ObservedCall("schedule_create", {"kind": "cron"}, None))
    assert not verdict.passed
    assert "left out cron" in verdict.reason


def test_an_argument_that_does_not_match_fails() -> None:
    verdict = score(_CASE, ObservedCall("schedule_create", {"cron": "0 5 * * *"}, None))
    assert not verdict.passed


def test_a_rejected_argument_fails_the_call() -> None:
    # Task 205: "every morning at 8" saved in UTC is the failure the case is about.
    call = ObservedCall("schedule_create", {"cron": "0 8 * * *", "timezone": "UTC"}, None)
    assert not score(_CASE, call).passed


def test_arguments_are_parsed_from_the_provider_call() -> None:
    call = observed(ToolCall("t1", "schedule_create", '{"cron": "0 8 * * *"}'))
    assert call == ObservedCall("schedule_create", {"cron": "0 8 * * *"}, None)
    assert observed(ToolCall("t2", "browser_check", "")).arguments_error is None
    assert first_call(()) is None


def test_unreadable_arguments_get_their_own_verdict() -> None:
    call = observed(ToolCall("t1", "schedule_create", "not json"))
    assert call.arguments_error == "arguments were not JSON"
    verdict = score(_CASE, call)
    assert not verdict.passed
    assert "arguments were not JSON" in verdict.reason
    listed = observed(ToolCall("t2", "schedule_create", '["cron"]'))
    assert listed.arguments_error == "arguments were not a JSON object"


def test_the_calendar_case_rejects_an_empty_window() -> None:
    case = next(case for case in CASES if case.id == "read-todays-calendar")
    empty = ObservedCall("calendar_events", {"from": "2026-12-12", "to": "2026-12-12"}, None)
    assert not score(case, empty).passed
    tomorrow = ObservedCall("calendar_events", {"from": "2026-12-12", "to": "2026-12-13"}, None)
    assert score(case, tomorrow).passed
    later_today = ObservedCall(
        "calendar_events",
        {"from": "2026-12-12", "to": "2026-12-12T23:59"},
        None,
    )
    assert score(case, later_today).passed
    earlier_today = ObservedCall(
        "calendar_events",
        {"from": "2026-12-12", "to": "2026-12-12T09:00"},
        None,
    )
    assert not score(case, earlier_today).passed


def test_case_ids_are_unique_and_count_matches_seeded_cases() -> None:
    assert len({case.id for case in CASES}) == len(CASES) == 12


def test_every_named_tool_is_served_or_planned() -> None:
    served = {spec.name for spec in served_tools()}
    unknown = tools_named(CASES) - served - set(PLANNED_TOOLS) - BUILTIN_TOOLS
    assert unknown == set()
    assert served.isdisjoint(PLANNED_TOOLS), "a planned tool landed: drop it from PLANNED_TOOLS"


@pytest.mark.parametrize("case", CASES, ids=[case.id for case in CASES])
def test_a_case_expecting_a_planned_tool_is_xfail_naming_its_task(case: ToolCase) -> None:
    planned = [PLANNED_TOOLS[e.tool] for e in case.expect if e.tool in PLANNED_TOOLS]
    if planned:
        assert case.xfail is not None
        assert all(task in case.xfail for task in planned)
    assert case.history[-1].role == "user"


def test_the_mac_screenshot_case_rejects_substitutes_and_unrequested_targets() -> None:
    """Task 917: the owner asked for the Mac screen, not an app read or a web page."""
    case = next(case for case in CASES if case.id == "mac-screenshot")
    for arguments in ("{}", ""):
        assert score(case, observed(ToolCall("id", "desktop_screenshot", arguments))).passed
    assert not score(case, observed(ToolCall("id", "desktop_screenshot", "null"))).passed
    for tool in ("shell_run", "apple_script", "desktop_look", "browser_screenshot"):
        assert not score(case, ObservedCall(tool, {}, None)).passed
    for name in ("app", "display", "path", "recipient", "arbitrary"):
        assert not score(case, ObservedCall("desktop_screenshot", {name: "other"}, None)).passed

        assert not score(case, ObservedCall("desktop_screenshot", {name: None}, None)).passed
