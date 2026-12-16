from maxd.api.responses import run_event_from_json
from maxd.approvals.types import (
    ApprovalDetail,
    ApprovalRequested,
    ApprovalResolved,
    ApprovalTitleArgs,
)
from maxd.json_types import JsonObject
from maxd.providers.events import event_from_dict, event_to_dict


def test_approval_run_events_match_maxkit_wire_shape() -> None:
    requested = ApprovalRequested(
        "approval-id",
        "system_settings",
        'Review "SOUL.md"',
        categories=("system_settings",),
        title_key="memory_edit",
        title_args=ApprovalTitleArgs(file="SOUL.md"),
        icon="memory",
        details=(ApprovalDetail("File", "SOUL.md"),),
        scope_offered=True,
    )
    resolved = ApprovalResolved("approval-id", "expired")
    for event, expected in (
        (
            requested,
            {
                "type": "approval_requested",
                "approval_id": "approval-id",
                "category": "system_settings",
                "categories": ["system_settings"],
                "summary": 'Review "SOUL.md"',
                "title_key": "memory_edit",
                "title_args": {
                    "site": "",
                    "app": "",
                    "control": "",
                    "goal": "",
                    "file": "SOUL.md",
                    "entry": "",
                    "username": "",
                },
                "icon": "memory",
                "scope_offered": True,
                "details": [
                    {"label": "File", "value": "SOUL.md", "sensitive": False, "kind": "detail"}
                ],
                "always_allow_site": None,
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


def test_approval_requested_without_presentation_still_parses() -> None:
    legacy: JsonObject = {
        "type": "approval_requested",
        "approval_id": "approval-id",
        "category": "send",
        "summary": "Send the reply",
    }
    event = event_from_dict(legacy)
    assert isinstance(event, ApprovalRequested)
    assert event.title_key == "generic" and event.icon == "generic" and event.details == ()
    assert event.categories == ("send",)
    assert run_event_from_json(legacy).model_dump() == {
        **legacy,
        "categories": ["send"],
        "title_key": "generic",
        "title_args": {
            "site": "",
            "app": "",
            "control": "",
            "goal": "",
            "file": "",
            "entry": "",
            "username": "",
        },
        "icon": "generic",
        "scope_offered": False,
        "details": [],
        "always_allow_site": None,
    }

    # An unknown title kind from a newer engine reads as generic, and an
    # old engine-worded title is never carried through.
    newer: JsonObject = {
        **legacy,
        "title": "Allow Max to frobnicate?",
        "title_key": "browser_frobnicate",
    }
    parsed = event_from_dict(newer)
    assert isinstance(parsed, ApprovalRequested)
    assert parsed.title_key == "generic"
