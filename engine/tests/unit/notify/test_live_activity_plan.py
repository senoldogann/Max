"""The dormant Live Activity planner: newest only, throttled progress."""

import pytest

from maxd.notify.live_activity import LiveActivityState
from maxd.notify.live_activity_plan import (
    PROGRESS_MIN_INTERVAL_SECONDS,
    REFRESH_AFTER_SECONDS,
    ActivityCandidate,
    RunOrigin,
    SentActivity,
    TokenAvailability,
    eligible,
    newest_candidate,
    plan_activity,
)

NOW = 1_000_000
ALL_TOKENS = TokenAvailability(start=True, sent_update=True, desired_update=True)
NO_TOKENS = TokenAvailability(start=False, sent_update=False, desired_update=False)


def candidate(
    run_id: str = "run-1",
    state: LiveActivityState | None = None,
    *,
    sequence: int = 1,
    origin: RunOrigin = "chat",
    owner_visible: bool = True,
) -> ActivityCandidate:
    return ActivityCandidate(
        run_id=run_id,
        conversation_id=f"chat-{run_id}",
        sequence=sequence,
        origin=origin,
        owner_visible=owner_visible,
        state=state or LiveActivityState("working", step_count=1),
    )


def sent(
    run_id: str = "run-1",
    state: LiveActivityState | None = None,
    *,
    sent_at: int = NOW,
    ended: bool = False,
) -> SentActivity:
    return SentActivity(run_id, state or LiveActivityState("working", 1), sent_at, ended)


@pytest.mark.parametrize(
    ("origin", "owner_visible", "expected"),
    [
        ("chat", True, True),
        ("scheduled", True, True),
        ("tidy", True, False),
        ("text_job", True, False),
        ("chat", False, False),
        ("scheduled", False, False),
    ],
)
def test_only_owner_and_schedule_runs_are_eligible(
    origin: RunOrigin, owner_visible: bool, expected: bool
) -> None:
    assert eligible(origin, owner_visible) is expected


def test_newest_eligible_wins_even_when_terminal() -> None:
    older = candidate("old", sequence=1)
    newer = candidate("new", LiveActivityState("done", 3), sequence=2, origin="scheduled")
    private = candidate("tidy", sequence=3, origin="tidy", owner_visible=False)
    assert newest_candidate([older, private, newer]) == newer
    assert newest_candidate([private]) is None
    assert newest_candidate([]) is None


def test_start_needs_a_start_token() -> None:
    assert plan_activity(None, candidate(), now=NOW, tokens=NO_TOKENS) == ()
    (decision,) = plan_activity(None, candidate(), now=NOW, tokens=ALL_TOKENS)
    assert (decision.action, decision.priority, decision.delete_row) == ("start", 10, False)


def test_a_finished_run_is_never_started() -> None:
    done = candidate(state=LiveActivityState("done", 2))
    assert plan_activity(None, done, now=NOW, tokens=ALL_TOKENS) == ()


def test_terminal_end_lingers_fifteen_minutes_and_deletes_the_row() -> None:
    done = candidate(state=LiveActivityState("failed", 2))
    (decision,) = plan_activity(sent(), done, now=NOW, tokens=ALL_TOKENS)
    assert decision.action == "end"
    assert decision.priority == 10
    assert decision.dismissal_seconds == 15 * 60
    assert decision.delete_row is True


def test_terminal_without_update_token_or_already_ended_forgets() -> None:
    done = candidate(state=LiveActivityState("done", 2))
    no_update = TokenAvailability(start=True, sent_update=False, desired_update=False)
    (decision,) = plan_activity(sent(), done, now=NOW, tokens=no_update)
    assert (decision.action, decision.delete_row) == ("forget", True)
    (decision,) = plan_activity(sent(ended=True), done, now=NOW, tokens=ALL_TOKENS)
    assert decision.action == "forget"


def test_newer_run_supersedes_with_immediate_silent_end_then_start() -> None:
    asking = LiveActivityState("asking", 1, "approval")
    decisions = plan_activity(
        sent("old", asking), candidate("new", sequence=2), now=NOW, tokens=ALL_TOKENS
    )
    assert [decision.action for decision in decisions] == ["end", "start"]
    end, start = decisions
    assert end.run_id == "old"
    assert end.state == LiveActivityState("stopped", 1)
    assert end.dismissal_seconds == 0
    assert end.delete_row is True
    assert start.run_id == "new"


def test_supersede_without_update_token_forgets_and_still_starts() -> None:
    tokens = TokenAvailability(start=True, sent_update=False, desired_update=False)
    decisions = plan_activity(sent("old"), candidate("new", sequence=2), now=NOW, tokens=tokens)
    assert [decision.action for decision in decisions] == ["forget", "start"]


def test_newer_run_that_already_ended_clears_the_older_activity() -> None:
    done = candidate("new", LiveActivityState("done", 1), sequence=2)
    (decision,) = plan_activity(sent("old"), done, now=NOW, tokens=ALL_TOKENS)
    assert (decision.action, decision.run_id, decision.dismissal_seconds) == ("end", "old", 0)


def test_no_desired_run_ends_or_forgets_the_held_activity() -> None:
    (decision,) = plan_activity(sent(), None, now=NOW, tokens=ALL_TOKENS)
    assert (decision.action, decision.state.phase, decision.dismissal_seconds) == (
        "end",
        "stopped",
        0,
    )
    (decision,) = plan_activity(sent(), None, now=NOW, tokens=NO_TOKENS)
    assert decision.action == "forget"
    assert plan_activity(None, None, now=NOW, tokens=ALL_TOKENS) == ()


def test_asking_edges_and_ask_kind_changes_are_immediate_priority_10() -> None:
    working = LiveActivityState("working", 1)
    approval = LiveActivityState("asking", 1, "approval")
    secret = LiveActivityState("asking", 1, "secret")
    for before, after in [(working, approval), (approval, working), (approval, secret)]:
        (decision,) = plan_activity(
            sent(state=before), candidate(state=after), now=NOW, tokens=ALL_TOKENS
        )
        assert (decision.action, decision.priority, decision.state) == ("update", 10, after)


def test_starting_to_working_is_immediate_priority_5() -> None:
    (decision,) = plan_activity(
        sent(state=LiveActivityState("starting")),
        candidate(state=LiveActivityState("working", 1)),
        now=NOW,
        tokens=ALL_TOKENS,
    )
    assert (decision.action, decision.priority) == ("update", 5)


def test_step_only_updates_are_throttled() -> None:
    desired = candidate(state=LiveActivityState("working", 2))
    early = NOW + PROGRESS_MIN_INTERVAL_SECONDS - 1
    assert plan_activity(sent(), desired, now=early, tokens=ALL_TOKENS) == ()
    due = NOW + PROGRESS_MIN_INTERVAL_SECONDS
    (decision,) = plan_activity(sent(), desired, now=due, tokens=ALL_TOKENS)
    assert (decision.action, decision.priority, decision.state.step_count) == ("update", 5, 2)


def test_identical_state_dedupes_until_the_stale_refresh() -> None:
    desired = candidate()
    assert (
        plan_activity(sent(), desired, now=NOW + REFRESH_AFTER_SECONDS - 1, tokens=ALL_TOKENS) == ()
    )
    (decision,) = plan_activity(sent(), desired, now=NOW + REFRESH_AFTER_SECONDS, tokens=ALL_TOKENS)
    assert (decision.action, decision.priority) == ("update", 5)
    asking = LiveActivityState("asking", 1, "approval")
    (decision,) = plan_activity(
        sent(state=asking),
        candidate(state=asking),
        now=NOW + REFRESH_AFTER_SECONDS,
        tokens=ALL_TOKENS,
    )
    assert decision.priority == 10


def test_no_update_token_waits_instead_of_restarting() -> None:
    tokens = TokenAvailability(start=True, sent_update=False, desired_update=False)
    asking = candidate(state=LiveActivityState("asking", 1, "approval"))
    assert plan_activity(sent(), asking, now=NOW, tokens=tokens) == ()


def test_step_count_never_goes_backwards() -> None:
    desired = candidate(state=LiveActivityState("working", 1))
    later = NOW + REFRESH_AFTER_SECONDS
    (decision,) = plan_activity(
        sent(state=LiveActivityState("working", 5)), desired, now=later, tokens=ALL_TOKENS
    )
    # The stale refresh still goes out, clamped to the count already shown.
    assert decision.state.step_count == 5


def test_ended_same_run_is_forgotten_never_resurrected() -> None:
    (decision,) = plan_activity(sent(ended=True), candidate(), now=NOW, tokens=ALL_TOKENS)
    assert (decision.action, decision.delete_row) == ("forget", True)
