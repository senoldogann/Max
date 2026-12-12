"""Tool cases: the pure scorer and the integrity of the seeded cases (task 337)."""

import pytest

from maxd.providers.base import ChatMessage, ToolCall
from support.evals.cases import CASES, PLANNED_TOOLS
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
    xfail=None,
)


def test_the_expected_call_with_matching_arguments_passes() -> None:
    verdict = score(_CASE, ObservedCall("schedule_create", {"cron": "0 8 * * *"}))
    assert verdict.passed


def test_any_listed_tool_passes() -> None:
    assert score(_CASE, ObservedCall("memory_recall", {"query": "weather"})).passed


def test_no_call_fails() -> None:
    verdict = score(_CASE, None)
    assert not verdict.passed
    assert "no tool call" in verdict.reason


def test_a_forbidden_call_fails() -> None:
    verdict = score(_CASE, ObservedCall("desktop_act", {}))
    assert not verdict.passed
    assert "must not" in verdict.reason


def test_an_unlisted_call_fails() -> None:
    assert not score(_CASE, ObservedCall("browser_navigate", {"url": "x"})).passed


def test_a_missing_argument_fails() -> None:
    verdict = score(_CASE, ObservedCall("schedule_create", {"kind": "cron"}))
    assert not verdict.passed
    assert "left out cron" in verdict.reason


def test_an_argument_that_does_not_match_fails() -> None:
    verdict = score(_CASE, ObservedCall("schedule_create", {"cron": "0 5 * * *"}))
    assert not verdict.passed


def test_a_rejected_argument_fails_the_call() -> None:
    # Task 205: "every morning at 8" saved in UTC is the failure the case is about.
    call = ObservedCall("schedule_create", {"cron": "0 8 * * *", "timezone": "UTC"})
    assert not score(_CASE, call).passed


def test_arguments_are_parsed_from_the_provider_call() -> None:
    call = observed(ToolCall("t1", "schedule_create", '{"cron": "0 8 * * *"}'))
    assert call == ObservedCall("schedule_create", {"cron": "0 8 * * *"})
    assert observed(ToolCall("t2", "browser_check", "not json")).arguments == {}
    assert first_call(()) is None


def test_case_ids_are_unique_and_there_are_five() -> None:
    assert len({case.id for case in CASES}) == len(CASES) == 5


def test_every_named_tool_is_served_or_planned() -> None:
    served = {spec.name for spec in served_tools()}
    unknown = tools_named(CASES) - served - set(PLANNED_TOOLS) - {"web_search"}
    assert unknown == set()
    assert served.isdisjoint(PLANNED_TOOLS), "a planned tool landed: drop it from PLANNED_TOOLS"


@pytest.mark.parametrize("case", CASES, ids=[case.id for case in CASES])
def test_a_case_expecting_a_planned_tool_is_xfail_naming_its_task(case: ToolCase) -> None:
    planned = [PLANNED_TOOLS[e.tool] for e in case.expect if e.tool in PLANNED_TOOLS]
    if planned:
        assert case.xfail is not None
        assert all(task in case.xfail for task in planned)
    assert case.history[-1].role == "user"
