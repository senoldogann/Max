"""The progress watchdog's verdict table (tasks 339 and 381).

``observe`` is pure: the history is every earlier call of the run, and the
verdict escalates nudge -> ask -> stop while the same pattern continues.
Times are stamped by hand, so the observation spans are exact.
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


def _ok(text: str, at: float) -> ObservedResult:
    return ObservedResult(text, False, at, False)


def _fail(text: str, at: float) -> ObservedResult:
    return ObservedResult(text, True, at, False)


def _held(text: str, is_error: bool, at: float) -> ObservedResult:
    """A result judged while the owner holds the run's live view."""
    return ObservedResult(text, is_error, at, True)


def _run(steps: list[tuple[ObservedCall, ObservedResult]]) -> list[Verdict]:
    history: tuple[HistoryEntry, ...] = ()
    verdicts: list[Verdict] = []
    for call, result in steps:
        verdicts.append(observe(history, call, result))
        history = (*history, history_entry(call, result))
    return verdicts


def _kinds(steps: list[tuple[ObservedCall, ObservedResult]]) -> list[str]:
    return [verdict.kind for verdict in _run(steps)]


def _nonce(index: int) -> str:
    return f"{index:016x}"


def _view(body: str, index: int) -> str:
    """A browser view as the adapter returns it, fresh nonce included."""
    nonce = _nonce(index)
    return (
        f'<web_content nonce="{nonce}" url="https://example.test/page">\n'
        f"# viewport 1280x800, scroll 0,2400\n{body}\n"
        f'</web_content nonce="{nonce}">'
    )


def _desktop(body: str, index: int) -> str:
    nonce = _nonce(index)
    return (
        f'App: Notes\n<untrusted-desktop nonce="{nonce}">\n{body}\n'
        f'</untrusted-desktop nonce="{nonce}">'
    )


_A = _call("browser_act", {"ref": "e1"})
_B = _call("browser_look", {})
_SCROLL = _call("browser_act", {"steps": [{"action": "scroll", "scroll_y": 800}]})
_NO_CHANGE = "# no change since the last observation (12 lines unchanged); the refs still hold"


def test_three_identical_failing_calls_nudge_then_ask_then_stop() -> None:
    steps = [(_A, _fail("no such element", float(second))) for second in range(6)]
    assert _kinds(steps) == ["ok", "ok", "nudge", "ask", "stop", "stop"]
    verdicts = _run(steps)
    assert "browser_act" in verdicts[2].text
    assert "ask the owner" in verdicts[3].text
    assert verdicts[4].text.startswith("Stopped:")


def test_identical_failing_calls_count_even_when_the_error_text_changes() -> None:
    steps = [(_A, _fail(f"failed at {second}", float(second))) for second in range(3)]
    assert _kinds(steps) == ["ok", "ok", "nudge"]


def test_argument_key_order_does_not_hide_a_repeat() -> None:
    first = _call("goal_update", {"id": "g1", "note": "x"})
    second = _call("goal_update", {"note": "x", "id": "g1"})
    steps = [(first, _fail("no", 0.0)), (second, _fail("no", 1.0)), (first, _fail("no", 2.0))]
    assert _kinds(steps) == ["ok", "ok", "nudge"]


def test_different_arguments_are_not_a_repeat() -> None:
    steps = [
        (_call("browser_navigate", {"url": f"https://example.test/{page}"}), _fail("down", 0.0))
        for page in range(3)
    ]
    assert _kinds(steps) == ["ok", "ok", "ok"]


def test_an_a_b_a_b_cycle_nudges_then_asks_then_stops() -> None:
    steps = [(_A, _ok("clicked", 0.0)), (_B, _ok(_view("same page", 1), 1.0))] * 3
    assert _kinds(steps) == ["ok", "ok", "ok", "nudge", "ask", "stop"]


def test_scrolling_and_looking_at_new_screens_is_progress() -> None:
    """Found in the task 339 round-2 review: the cycle pattern compared
    only call signatures, so scrolling a long page and looking at each
    new screen escalated to a stop even though every look differed."""
    steps: list[tuple[ObservedCall, ObservedResult]] = []
    for screen in range(8):
        steps.append((_SCROLL, _ok(_view(f"# changed: screen {screen}", screen), float(screen))))
        steps.append((_B, _ok(_view(f"screen {screen}", 100 + screen), float(screen))))
    assert _kinds(steps) == ["ok"] * 16


def test_paging_with_the_same_next_ref_is_progress() -> None:
    """Found in the task 339 round-2 review: clicking the same Next ref
    and reading each new page is a cycle of signatures, not of results."""
    next_page = _call("browser_act", {"steps": [{"action": "click", "ref": "e9"}]})
    steps: list[tuple[ObservedCall, ObservedResult]] = []
    for page in range(2, 8):
        steps.append((next_page, _ok(_view(f"page {page} opened", page), float(page))))
        steps.append((_B, _ok(_view(f"page {page} contents", 100 + page), float(page))))
    assert _kinds(steps) == ["ok"] * 12


def test_desktop_key_down_and_looking_at_new_screens_is_progress() -> None:
    """Found in the task 339 round-2 review: the desktop form of the
    scroll-and-look cycle, a Down key and a look at each new screen."""
    down = _call("desktop_act", {"steps": [{"action": "press", "key": "Down"}]})
    look = _call("desktop_look", {})
    steps: list[tuple[ObservedCall, ObservedResult]] = []
    for screen in range(8):
        steps.append((down, _ok(_desktop(f"row {screen}", screen), float(screen))))
        steps.append((look, _ok(_desktop(f"row {screen}", 100 + screen), float(screen))))
    assert _kinds(steps) == ["ok"] * 16


#: Two tools whose results are plain text and can repeat, with the texts
#: they really return.
_NOTED = _call("goal_update_progress", {"goal_id": "g1", "note": "Checked the page again."})
_CHECK = _call("browser_check", {})
_PROGRESS_TEXT = "Progress updated."
_NO_CHECK_TEXT = "none: no human check is showing on this page."


def test_two_calls_that_keep_returning_the_same_results_are_a_cycle() -> None:
    """Task 339 round-2 review: once neither result changes any more, the
    same two calls alternating are a cycle."""
    steps = [(_NOTED, _ok(_PROGRESS_TEXT, 0.0)), (_CHECK, _ok(_NO_CHECK_TEXT, 1.0))] * 3
    assert _kinds(steps) == ["ok", "ok", "ok", "nudge", "ask", "stop"]


def test_a_changed_result_clears_the_cycle_until_it_settles() -> None:
    """Task 339 round-2 review: a result that changes clears the pattern;
    counting resumes only once both results repeat unchanged."""
    steps = [
        (_NOTED, _ok(_PROGRESS_TEXT, 0.0)),
        (_CHECK, _ok("unreadable: the page could not be read, look at it.", 1.0)),
        (_NOTED, _ok(_PROGRESS_TEXT, 2.0)),
        (_CHECK, _ok(_NO_CHECK_TEXT, 3.0)),
        (_NOTED, _ok(_PROGRESS_TEXT, 4.0)),
        (_CHECK, _ok(_NO_CHECK_TEXT, 5.0)),
        (_NOTED, _ok(_PROGRESS_TEXT, 6.0)),
        (_CHECK, _ok(_NO_CHECK_TEXT, 7.0)),
    ]
    assert _kinds(steps) == ["ok"] * 5 + ["nudge", "ask", "stop"]


def test_a_cycle_needs_two_distinct_calls() -> None:
    # AAAA is the repeat pattern, not a cycle: the third call already nudges.
    steps = [(_A, _ok("clicked", float(second))) for second in range(3)]
    assert _kinds(steps) == ["ok", "ok", "nudge"]


def test_identical_successful_action_calls_with_identical_results_are_a_repeat() -> None:
    navigate = _call("browser_navigate", {"url": "https://example.test/page"})
    steps = [(navigate, _ok(_view("same page", index), float(index))) for index in range(5)]
    assert _kinds(steps) == ["ok", "ok", "nudge", "ask", "stop"]


def test_polling_with_changing_results_is_progress() -> None:
    steps = [(_B, _ok(_view(f"progress {second}", second), float(second))) for second in range(6)]
    assert _kinds(steps) == ["ok"] * 6


def test_a_failure_streak_nudges_then_asks_then_stops() -> None:
    steps = [(_call(f"tool_{index}", {}), _fail("no", float(index))) for index in range(9)]
    assert _kinds(steps) == ["ok", "ok", "ok", "ok", "nudge", "nudge", "ask", "ask", "stop"]


def test_a_success_breaks_the_failure_streak() -> None:
    steps = [(_call(f"tool_{index}", {}), _fail("no", float(index))) for index in range(4)]
    steps.append((_B, _ok(_view("page", 1), 4.0)))
    steps.extend((_call(f"other_{index}", {}), _fail("no", float(index))) for index in range(4))
    assert _kinds(steps) == ["ok"] * 9


def test_changing_approach_after_a_nudge_clears_the_pattern() -> None:
    steps = [(_A, _fail("no", float(second))) for second in range(3)]
    steps.append((_B, _ok(_view("page", 1), 3.0)))
    steps.append((_A, _fail("no", 4.0)))
    assert _kinds(steps) == ["ok", "ok", "nudge", "ok", "ok"]


def test_ok_verdicts_carry_no_text() -> None:
    [verdict] = _run([(_B, _ok(_view("page", 1), 0.0))])
    assert verdict == Verdict("ok", "")


def test_repeated_surface_calls_while_the_owner_holds_the_view_stay_ok() -> None:
    """Found in the task 381 review: ``_held`` results are parked, so the
    owner steering the live view never reads as the agent repeating itself."""
    steps = [(_A, _held("no such element", True, float(second))) for second in range(6)]
    assert _kinds(steps) == ["ok"] * 6
