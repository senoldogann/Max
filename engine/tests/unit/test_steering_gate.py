"""Which tool boundaries may claim queued owner messages (task 742)."""

from maxd.agent.progress import ObservedCall, ObservedResult
from maxd.agent.run_context import RunActivity
from maxd.agent.tools.mcp_server import takes_owner_steering


def test_a_running_main_agent_call_takes_steering() -> None:
    assert takes_owner_steering(RunActivity(), None)


def test_no_steering_after_a_terminal_tool_ended_the_turn() -> None:
    """Found by dot's audit of main d7a237a5 (task 742): ``ask_owner`` ended
    the turn, yet its boundary claimed the queued message into a reply the
    stream then discarded."""
    activity = RunActivity()
    activity.end_turn()
    assert not takes_owner_steering(activity, None)


def test_no_steering_after_the_watchdog_stopped_the_run() -> None:
    """Found by dot's audit of main d7a237a5 (task 742): a stop verdict ends
    the run without reading on, so a claim at that boundary lost the message."""
    activity = RunActivity()
    call = ObservedCall("fixture_click", {"ref": "e1"})
    result = ObservedResult("no such element", True, 0.0, False)
    while activity.stop_reason() is None:
        activity.observe(call, result)
    assert not takes_owner_steering(activity, None)
