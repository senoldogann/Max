"""The progress watchdog's verdict table (task 339).

``observe`` is pure: the history is every earlier call of the run, and the
verdict escalates nudge -> ask -> stop while the same pattern continues.
"""

from maxd.agent.progress import (
    HistoryEntry,
    ObservedCall,
    ObservedResult,
    Verdict,
    history_entry,
    observe,
)
from maxd.json_types import JsonObject


def _call(name: str, arguments: JsonObject) -> ObservedCall:
    return ObservedCall(name, arguments)


def _fail(text: str) -> ObservedResult:
    return ObservedResult(text, True)


def _ok(text: str) -> ObservedResult:
    return ObservedResult(text, False)


def _run(steps: list[tuple[ObservedCall, ObservedResult]]) -> list[Verdict]:
    history: tuple[HistoryEntry, ...] = ()
    verdicts: list[Verdict] = []
    for call, result in steps:
        verdicts.append(observe(history, call, result))
        history = (*history, history_entry(call, result))
    return verdicts


def _kinds(steps: list[tuple[ObservedCall, ObservedResult]]) -> list[str]:
    return [verdict.kind for verdict in _run(steps)]


_A = _call("browser_act", {"ref": "e1"})
_B = _call("browser_look", {})


def test_three_identical_failing_calls_nudge_then_ask_then_stop() -> None:
    steps = [(_A, _fail("no such element"))] * 6
    assert _kinds(steps) == ["ok", "ok", "nudge", "ask", "stop", "stop"]
    verdicts = _run(steps)
    assert "browser_act" in verdicts[2].text
    assert "ask the owner" in verdicts[3].text
    assert verdicts[4].text.startswith("Stopped:")


def test_identical_failing_calls_count_even_when_the_error_text_changes() -> None:
    steps = [(_A, _fail(f"failed at {second}")) for second in range(3)]
    assert _kinds(steps) == ["ok", "ok", "nudge"]


def test_argument_key_order_does_not_hide_a_repeat() -> None:
    first = _call("goal_update", {"id": "g1", "note": "x"})
    second = _call("goal_update", {"note": "x", "id": "g1"})
    steps = [(first, _fail("no")), (second, _fail("no")), (first, _fail("no"))]
    assert _kinds(steps) == ["ok", "ok", "nudge"]


def test_different_arguments_are_not_a_repeat() -> None:
    steps = [
        (_call("browser_navigate", {"url": f"https://example.test/{page}"}), _fail("down"))
        for page in range(3)
    ]
    assert _kinds(steps) == ["ok", "ok", "ok"]


def test_an_a_b_a_b_cycle_nudges_then_asks_then_stops() -> None:
    steps = [(_A, _ok("clicked")), (_B, _ok("same page"))] * 3
    assert _kinds(steps) == ["ok", "ok", "ok", "nudge", "ask", "stop"]


def test_a_cycle_needs_two_distinct_calls() -> None:
    # AAAA is the repeat pattern, not a cycle: the third call already nudges.
    steps = [(_B, _ok("same page"))] * 3
    assert _kinds(steps) == ["ok", "ok", "nudge"]


def test_identical_successful_calls_with_identical_results_are_a_repeat() -> None:
    steps = [(_B, _ok("unchanged"))] * 5
    assert _kinds(steps) == ["ok", "ok", "nudge", "ask", "stop"]


def test_polling_with_changing_results_is_progress() -> None:
    steps = [(_B, _ok(f"progress {second}")) for second in range(6)]
    assert _kinds(steps) == ["ok"] * 6


def test_a_failure_streak_nudges_then_asks_then_stops() -> None:
    steps = [(_call(f"tool_{index}", {}), _fail("no")) for index in range(9)]
    assert _kinds(steps) == [
        "ok",
        "ok",
        "ok",
        "ok",
        "nudge",
        "nudge",
        "ask",
        "ask",
        "stop",
    ]


def test_a_success_breaks_the_failure_streak() -> None:
    steps = [(_call(f"tool_{index}", {}), _fail("no")) for index in range(4)]
    steps.append((_B, _ok("page")))
    steps.extend((_call(f"other_{index}", {}), _fail("no")) for index in range(4))
    assert _kinds(steps) == ["ok"] * 9


def test_changing_approach_after_a_nudge_clears_the_pattern() -> None:
    steps = [(_A, _fail("no"))] * 3
    steps.append((_B, _ok("page")))
    steps.append((_A, _fail("no")))
    assert _kinds(steps) == ["ok", "ok", "nudge", "ok", "ok"]


def test_ok_verdicts_carry_no_text() -> None:
    [verdict] = _run([(_B, _ok("page"))])
    assert verdict == Verdict("ok", "")
