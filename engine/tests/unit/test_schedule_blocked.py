"""A schedule pinned to another provider names why it cannot run."""

from datetime import datetime

from maxd.schedules.models import ScheduleBlocked, ScheduleOut, schedule_blocked


def _schedule(provider: str) -> ScheduleOut:
    return ScheduleOut.model_validate(
        {
            "id": "weekly",
            "prompt": "Summarize",
            "kind": "cron",
            "cron": "0 9 * * *",
            "provider": provider,
            "created_at": datetime.fromisoformat("2026-12-01T10:00:00Z"),
            "last_slot": None,
        }
    )


def test_matching_provider_is_not_blocked() -> None:
    assert schedule_blocked(_schedule("opencode-go"), "opencode-go") is None


def test_mismatched_provider_names_both_providers() -> None:
    assert schedule_blocked(_schedule("claude-api"), "claude-subscription") == ScheduleBlocked(
        kind="provider_mismatch",
        provider="claude-api",
        configured_provider="claude-subscription",
    )
