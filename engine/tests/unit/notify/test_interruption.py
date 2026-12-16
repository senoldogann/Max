"""Task 442: only approvals and blocked runs interrupt, grouped by chat."""

from typing import cast

import pytest

from maxd.json_types import JsonObject
from maxd.notify import payloads


@pytest.mark.parametrize(
    ("payload", "level"),
    [
        (
            payloads.approval_payload(
                "a", "Approval", "browser_submit_form", "run", "chat", ("send",)
            ),
            "time-sensitive",
        ),
        (payloads.blocked_payload("run", "chat", "Desktop is blocked", None), "time-sensitive"),
        (payloads.blocked_payload("run", "chat", "Usage is blocked", 123), "time-sensitive"),
        (payloads.finished_payload("run", "chat", "Schedule", "Done"), "active"),
        (payloads.chat_finished_payload("run", "chat", "Done"), "active"),
        (payloads.chat_failed_payload("run", "chat", "Failed"), "active"),
        (payloads.failed_payload("run", "chat", "schedule", None), "active"),
        (payloads.disabled_payload("run", "chat", "schedule", None), "active"),
        (payloads.secret_payload("request", "example.invalid", "chat"), "active"),
    ],
)
def test_chat_pushes_use_the_canonical_thread(payload: JsonObject, level: str) -> None:
    aps = cast(JsonObject, payload["aps"])
    assert aps["interruption-level"] == level
    assert aps["thread-id"] == "chat"
    assert payloads.fits(payload)


def test_an_unknown_chat_does_not_fall_back_to_the_run_or_preview() -> None:
    for payload in (
        payloads.approval_payload("a", "Approval", "browser_submit_form", "run", None, ("send",)),
        payloads.secret_payload("request", "example.invalid"),
        payloads.standing_changed_payload("soul", "run"),
    ):
        assert "thread-id" not in cast(JsonObject, payload["aps"])
