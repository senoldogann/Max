"""The first stop verdict reports to the sink, later ones do not (task 370)."""

from pathlib import Path

from maxd.agent.progress import ObservedCall, ObservedResult
from maxd.agent.run_context import RunActivity
from maxd.api.run_progress_stop import NoProgressStop
from maxd.api.run_watchdogs import StopOutcome
from maxd.providers.base import Error


def test_the_first_stop_verdict_reports_to_the_sink_once() -> None:
    activity = RunActivity()
    reported: list[str] = []
    activity.stop_sink = reported.append
    call = ObservedCall("fixture_click", {"ref": "e1"})
    result = ObservedResult("no such element", True, 0.0, False)

    kinds = [activity.observe(call, result)[0].kind for _ in range(4)]
    assert kinds == ["ok", "ok", "nudge", "ask"]
    assert reported == []

    verdict, first_stop = activity.observe(call, result)
    assert verdict.kind == "stop" and first_stop
    assert reported == [verdict.text]
    assert activity.stop_reason() == verdict.text

    assert not activity.observe(call, result)[1]
    assert reported == [verdict.text]


def test_a_stop_reported_after_shutdown_gathered_starts_nothing() -> None:
    # Review of task 370: no end task may be left pending by shutdown.
    async def end(run_id: str, event: Error) -> StopOutcome:
        raise AssertionError("a closed progress stop must not end a run")

    stop = NoProgressStop(Path("unused.db"), end, lambda: None)
    stop.closed = True
    stop.schedule("run-1", True, "Stopped: repeated")
    assert stop.tasks == set()
