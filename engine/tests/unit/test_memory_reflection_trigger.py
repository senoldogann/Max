"""Reflection trigger decision: quiet, caps, policy skip (task 544)."""

from datetime import UTC, datetime, timedelta

from maxd.memory.reflection_trigger import TriggerState, decide

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def state(**overrides: object) -> TriggerState:
    fields: dict[str, object] = {
        "kind": "chat",
        "watermark": NOW - timedelta(hours=2),
        "newest_owner_at": NOW - timedelta(hours=1),
        "last_message_at": NOW - timedelta(minutes=45),
        "passes_today": 0,
        "failures": 0,
        "memory_effective": "allow",
        "in_flight": False,
        "shutting_down": False,
        "day_ends_at": NOW + timedelta(hours=10),
    }
    fields.update(overrides)
    return TriggerState(**fields)  # type: ignore[arg-type]


def test_quiet_chat_with_new_owner_messages_runs() -> None:
    decision = decide(state(), NOW)
    assert decision.action == "run"
    assert decision.reason == "due"


def test_scheduled_conversation_runs_engine_never_does() -> None:
    assert decide(state(kind="schedule"), NOW).action == "run"
    decision = decide(state(kind="engine"), NOW)
    assert (decision.action, decision.reason) == ("skip", "engine_conversation")
    assert decision.retry_at is None
    assert decision.advance_watermark is False


def test_not_quiet_waits_until_thirty_minutes_after_the_last_message() -> None:
    last = NOW - timedelta(minutes=10)
    decision = decide(state(last_message_at=last), NOW)
    assert (decision.action, decision.reason) == ("wait", "not_quiet")
    assert decision.retry_at == last + timedelta(minutes=30)


def test_exactly_thirty_minutes_quiet_runs() -> None:
    assert decide(state(last_message_at=NOW - timedelta(minutes=30)), NOW).action == "run"


def test_ask_and_block_skip_without_advancing_or_retrying() -> None:
    for effective in ("ask", "block"):
        decision = decide(state(memory_effective=effective), NOW)
        assert (decision.action, decision.reason) == ("skip", f"policy_{effective}")
        assert decision.retry_at is None
        assert decision.advance_watermark is False


def test_nothing_new_skips() -> None:
    decision = decide(state(newest_owner_at=NOW - timedelta(hours=2)), NOW)
    assert (decision.action, decision.reason) == ("skip", "nothing_new")
    assert decide(state(newest_owner_at=None), NOW).reason == "nothing_new"


def test_daily_cap_waits_for_the_next_day() -> None:
    decision = decide(state(passes_today=12), NOW)
    assert (decision.action, decision.reason) == ("wait", "daily_cap")
    assert decision.retry_at == NOW + timedelta(hours=10)
    assert decide(state(passes_today=11), NOW).action == "run"


def test_two_failures_advance_the_watermark_instead_of_running() -> None:
    target = NOW - timedelta(minutes=50)
    decision = decide(
        state(failures=2, failure_examined_through=target, failure_examined_through_id="m9"), NOW
    )
    assert (decision.action, decision.reason) == ("skip", "failures_exhausted")
    assert decision.advance_watermark is True
    assert decision.advance_to == target
    assert decision.advance_to_id == "m9"
    assert decide(state(failures=1), NOW).action == "run"


def test_failures_without_a_stored_target_never_guess_an_advance() -> None:
    # Independent review: the advance target must be the failed
    # selection's stored examined_through, not "newest message" or a
    # guess; without it the decision fails closed.
    for target in (None, NOW - timedelta(hours=3)):
        decision = decide(state(failures=2, failure_examined_through=target), NOW)
        assert (decision.action, decision.reason) == ("skip", "failures_exhausted")
        assert decision.advance_watermark is False
        assert decision.advance_to is None
        assert decision.advance_to_id is None


def test_unknown_kind_and_policy_fail_closed() -> None:
    # Independent review: allowlist, not denylist — only chat/schedule
    # kinds and exactly "allow" may run; case variants skip too.
    for kind in ("scheduled", "Chat", "CHAT", "", "tidy"):
        decision = decide(state(kind=kind), NOW)
        assert (decision.action, decision.reason) == ("skip", "unknown_conversation_kind")
    for effective in ("Allow", "ALLOW", "", "allowed", "ask ", "block\n"):
        decision = decide(state(memory_effective=effective), NOW)
        assert decision.action == "skip"
        assert decision.reason == "policy_unknown"
        assert decision.advance_watermark is False


def test_in_flight_and_shutdown_start_nothing() -> None:
    assert decide(state(in_flight=True), NOW).action == "wait"
    decision = decide(state(shutting_down=True), NOW)
    assert (decision.action, decision.reason) == ("skip", "shutting_down")


def test_same_timestamp_pair_comparisons() -> None:
    # The (created_at, id) pair contract: a newest owner message at the
    # watermark's exact timestamp is new when its id is after the
    # watermark id, and a failure target at that timestamp advances
    # only when its id is after it too.
    at = NOW - timedelta(hours=2)
    assert decide(state(watermark_id="a", newest_owner_at=at, newest_owner_id="b"), NOW).action == (
        "run"
    )
    assert (
        decide(state(watermark_id="b", newest_owner_at=at, newest_owner_id="a"), NOW).reason
        == "nothing_new"
    )
    decision = decide(
        state(
            watermark_id="a",
            failures=2,
            failure_examined_through=at,
            failure_examined_through_id="b",
        ),
        NOW,
    )
    assert decision.advance_watermark is True
    assert (decision.advance_to, decision.advance_to_id) == (at, "b")
    stale = decide(
        state(
            watermark_id="b",
            failures=2,
            failure_examined_through=at,
            failure_examined_through_id="a",
        ),
        NOW,
    )
    assert stale.advance_watermark is False
    assert stale.advance_to is None
