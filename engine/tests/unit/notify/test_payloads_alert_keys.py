"""Every push alert uses only the keys Apple's ``aps.alert`` dictionary defines.

Found by dot's audit of main d7a237a5 (task 738): the builders sent
``body-loc-key`` and ``body-loc-args``, which APNs does not know, so an
alert carrying only a localized body showed nothing to read.
"""

from typing import cast

import pytest

from maxd.json_types import JsonObject
from maxd.notify.payloads import (
    approval_payload,
    chat_failed_payload,
    chat_finished_payload,
    disabled_payload,
    failed_payload,
    finished_payload,
    help_payload,
)

#: The alert keys Apple documents for a remote notification payload.
APPLE_ALERT_KEYS = frozenset(
    {
        "title",
        "subtitle",
        "body",
        "launch-image",
        "title-loc-key",
        "title-loc-args",
        "subtitle-loc-key",
        "subtitle-loc-args",
        "loc-key",
        "loc-args",
    }
)

LOCALIZED_BODY_PAYLOADS: dict[str, JsonObject] = {
    "approval": approval_payload(
        "approval-1",
        "Read a code",
        "messages_read_code",
        "run-1",
        "conv-1",
        ("send",),
        body_loc=("Max wants to read a code from Messages for %@.", ("sites.google.com",)),
    ),
    "help": help_payload("help-1", "captcha", "run-1", "conv-1"),
    "finished": finished_payload("run-1", "conv-1", None, None),
    "chat_finished": chat_finished_payload("run-1", "conv-1", None),
    "chat_failed": chat_failed_payload("run-1", "conv-1", "boom", "This scheduled run failed."),
    "failed": failed_payload("run-1", "conv-1", "schedule-1", None),
    "disabled": disabled_payload("run-1", "conv-1", "schedule-1", "Check the inbox"),
}


def _alert(payload: JsonObject) -> JsonObject:
    return cast(JsonObject, cast(JsonObject, payload["aps"])["alert"])


@pytest.mark.parametrize("name", sorted(LOCALIZED_BODY_PAYLOADS))
def test_a_localized_body_uses_apple_alert_keys(name: str) -> None:
    alert = _alert(LOCALIZED_BODY_PAYLOADS[name])
    assert set(alert) <= APPLE_ALERT_KEYS
    assert "loc-key" in alert


def test_body_arguments_ride_in_loc_args() -> None:
    alert = _alert(LOCALIZED_BODY_PAYLOADS["approval"])
    assert alert["loc-key"] == "Max wants to read a code from Messages for %@."
    assert alert["loc-args"] == ["sites.google.com"]
