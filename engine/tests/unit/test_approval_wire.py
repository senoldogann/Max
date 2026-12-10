from maxd.api.responses import run_event_from_json
from maxd.approvals.types import ApprovalRequested, ApprovalResolved
from maxd.providers.base import event_from_dict, event_to_dict


def test_approval_run_events_match_maxkit_wire_shape() -> None:
    requested = ApprovalRequested("approval-id", "system_settings", 'Review "SOUL.md"')
    resolved = ApprovalResolved("approval-id", "expired")
    for event, expected in (
        (
            requested,
            {
                "type": "approval_requested",
                "approval_id": "approval-id",
                "category": "system_settings",
                "summary": 'Review "SOUL.md"',
            },
        ),
        (
            resolved,
            {"type": "approval_resolved", "approval_id": "approval-id", "status": "expired"},
        ),
    ):
        actual = event_to_dict(event)
        assert actual == expected
        assert run_event_from_json(actual).model_dump() == expected
        assert event_from_dict(actual) == event
