"""The APNs payloads, the word-boundary cut and the size limit."""

from typing import cast

import pytest

from maxd.approvals.types import (
    APPROVAL_CATEGORIES,
    CATEGORIES_KNOWN_TO_SUPPORTED_APPS,
    CATEGORIES_NOT_YET_KNOWN_TO_SUPPORTED_APPS,
)
from maxd.json_types import JsonObject
from maxd.notify.payloads import (
    APPROVAL_CATEGORY,
    APPROVAL_DENY_ONLY_CATEGORY,
    APPROVAL_OPEN_CATEGORY,
    BLOCKED_CATEGORY,
    FINISHED_CATEGORY,
    MAX_PAYLOAD_BYTES,
    approval_payload,
    approval_push_category,
    background_payload,
    blocked_payload,
    cut_on_word,
    disabled_payload,
    failed_payload,
    finished_payload,
    payload_size,
    standing_changed_payload,
    with_badge,
)


def _aps(payload: JsonObject) -> JsonObject:
    return cast(JsonObject, payload["aps"])


def _alert(payload: JsonObject) -> JsonObject:
    return cast(JsonObject, _aps(payload)["alert"])


def test_a_cut_ends_on_a_word_boundary() -> None:
    assert cut_on_word("Merhaba dünya, nasılsın?", 10) == "Merhaba…"
    assert cut_on_word("  iki\nsatır  ", 40) == "iki satır"
    assert cut_on_word("kısa", 40) == "kısa"


def test_a_single_long_word_is_cut_at_the_limit() -> None:
    assert cut_on_word("supercalifragilistic", 10) == "supercali…"


def test_an_approval_matches_the_contract_exactly() -> None:
    payload = approval_payload(
        "approval-1", "Send: Send reply to Ada", "browser_submit_form", "run-1", "conv-1", ("send",)
    )
    assert payload == {
        "aps": {
            "alert": {
                "title-loc-key": "Max is waiting for you",
                "body": "Send: Send reply to Ada",
            },
            "sound": "default",
            "category": APPROVAL_CATEGORY,
            "interruption-level": "time-sensitive",
            "thread-id": "conv-1",
        },
        "kind": "approval",
        "approval_id": "approval-1",
        "summary": "Send: Send reply to Ada",
        "title_key": "browser_submit_form",
        "run_id": "run-1",
        "conversation_id": "conv-1",
    }
    assert set(payload) == {
        "aps",
        "kind",
        "approval_id",
        "summary",
        "title_key",
        "run_id",
        "conversation_id",
    }
    assert set(_alert(payload)) == {"title-loc-key", "body"}


def test_a_long_summary_is_cut_and_stays_inside_the_size_limit() -> None:
    payload = approval_payload(
        "approval-1",
        "çok uzun bir özet " * 500,
        "browser_submit_form",
        "run-1",
        "conv-1",
        ("send",),
    )
    body = _alert(payload)["body"]
    assert isinstance(body, str) and body.endswith("…")
    assert "\n" not in body
    assert payload["summary"] == body
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES


def test_a_finished_run_matches_the_contract_exactly() -> None:
    payload = finished_payload("run-1", "conv-1", "Check the inbox", "Checked 3 messages.")
    assert payload == {
        "aps": {
            "alert": {"title": "Check the inbox", "body": "Checked 3 messages."},
            "sound": "default",
            "category": FINISHED_CATEGORY,
            "interruption-level": "active",
            "thread-id": "conv-1",
        },
        "kind": "run_finished",
        "run_id": "run-1",
        "conversation_id": "conv-1",
    }
    assert set(payload) == {"aps", "kind", "run_id", "conversation_id"}
    assert set(_alert(payload)) == {"title", "body"}


def test_a_finished_run_without_a_prompt_or_reply_uses_localized_fallbacks() -> None:
    payload = finished_payload("run-1", "conv-1", None, None)
    assert _alert(payload) == {"title-loc-key": "Scheduled work", "body-loc-key": "Finished."}
    assert _aps(payload)["category"] == FINISHED_CATEGORY
    assert payload["kind"] == "run_finished"
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES


def test_a_finished_run_without_a_reply_keeps_its_prompt_title() -> None:
    payload = finished_payload("run-1", "conv-1", "Check the inbox", None)
    assert _alert(payload) == {"title": "Check the inbox", "body-loc-key": "Finished."}


def test_a_blocked_run_matches_the_contract_exactly() -> None:
    payload = blocked_payload("run-1", "conv-1", "The five-hour limit is used up.", None)
    assert payload == {
        "aps": {
            "alert": {
                "title-loc-key": "Max is blocked",
                "body": "The five-hour limit is used up.",
            },
            "sound": "default",
            "category": BLOCKED_CATEGORY,
            "interruption-level": "time-sensitive",
            "thread-id": "conv-1",
        },
        "kind": "run_blocked",
        "run_id": "run-1",
        "conversation_id": "conv-1",
    }
    assert set(payload) == {"aps", "kind", "run_id", "conversation_id"}
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES


def test_a_blocked_run_carries_the_reset_time_outside_the_body() -> None:
    payload = blocked_payload("run-1", "conv-1", "The five-hour limit is used up.", 1796883000)
    assert payload["resets_at"] == 1796883000
    assert _aps(payload)["category"] == BLOCKED_CATEGORY
    assert _alert(payload)["body"] == "The five-hour limit is used up."
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES


def test_a_soul_change_has_a_fixed_title_and_no_file_text() -> None:
    payload = standing_changed_payload("soul", "run-1")
    assert payload == {
        "aps": {
            "alert": {"title-loc-key": "Max changed its SOUL.md"},
            "sound": "default",
            "interruption-level": "active",
        },
        "kind": "soul_changed",
        "run_id": "run-1",
    }
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES


def test_an_identity_change_has_a_fixed_title_and_no_file_text() -> None:
    """Review-423: an approved IDENTITY.md write notifies like SOUL.md."""
    payload = standing_changed_payload("identity", "run-1")
    assert payload == {
        "aps": {
            "alert": {"title-loc-key": "Max changed its IDENTITY.md"},
            "sound": "default",
            "interruption-level": "active",
        },
        "kind": "identity_changed",
        "run_id": "run-1",
    }
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES


def test_a_failed_run_matches_the_contract_exactly() -> None:
    payload = failed_payload("run-1", "conv-1", "schedule-1", "Check the inbox")
    assert payload == {
        "aps": {
            "alert": {
                "title": "Check the inbox",
                "body-loc-key": "This scheduled run failed.",
            },
            "sound": "default",
            "interruption-level": "active",
            "thread-id": "conv-1",
        },
        "kind": "run_failed",
        "run_id": "run-1",
        "conversation_id": "conv-1",
        "schedule_id": "schedule-1",
    }
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES


def test_a_disabled_schedule_pushes_the_final_localized_body() -> None:
    payload = disabled_payload("run-1", "conv-1", "schedule-1", None)
    assert _alert(payload) == {
        "title-loc-key": "Scheduled work",
        "body-loc-key": "It failed 10 times in a row, so Max turned this schedule off.",
    }
    assert payload["kind"] == "schedule_disabled"
    assert payload["run_id"] == "run-1" and payload["conversation_id"] == "conv-1"
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES


@pytest.mark.parametrize(
    "title_key",
    [
        "memory_append",
        "memory_edit",
        "goal_update",
        "schedule_create",
        "generic",
        "a_title_key_from_a_newer_engine",
    ],
)
def test_a_stored_text_approval_push_has_no_allow_category(title_key: str) -> None:
    # Round 2 of task 319: the push body is only the summary, so an
    # approval whose card promises the whole stored text (and any title
    # key this engine does not know) opens the card instead of offering
    # Allow from the notification.
    payload = approval_payload(
        "approval-1", "Memory: memory_append", title_key, "run-1", "conv-1", ("memory",)
    )
    assert _aps(payload)["category"] == APPROVAL_OPEN_CATEGORY


@pytest.mark.parametrize(
    "title_key",
    [
        "browser_open_site",
        "browser_read_site",
        "browser_use_control",
        "browser_submit_form",
        "desktop_read_app",
        "desktop_control_app",
        "settings_change",
        "goal_read",
    ],
)
def test_an_ordinary_approval_push_keeps_the_allow_category(title_key: str) -> None:
    payload = approval_payload(
        "approval-1", "Send: Send reply to Ada", title_key, "run-1", "conv-1", ("send",)
    )
    assert _aps(payload)["category"] == APPROVAL_CATEGORY


def test_an_approval_covering_a_newer_category_pushes_deny_only() -> None:
    """Found by the task 507 review (task 528): an app that does not know
    a newer category must not be offered Allow on the lock screen."""
    payload = approval_payload(
        "approval-1", "Run: ls", "settings_change", "run-1", "conv-1", ("run_commands",)
    )
    assert _aps(payload)["category"] == APPROVAL_DENY_ONLY_CATEGORY
    mixed = approval_payload(
        "approval-1", "Run and send", "settings_change", "run-1", "conv-1", ("send", "run_commands")
    )
    assert _aps(mixed)["category"] == APPROVAL_DENY_ONLY_CATEGORY
    assert approval_push_category(("send", "payment"), "browser_submit_form") == APPROVAL_CATEGORY
    assert approval_push_category((), "browser_submit_form") == APPROVAL_DENY_ONLY_CATEGORY


def test_every_category_is_placed_in_or_out_of_the_known_set() -> None:
    """Task 528: adding a category without deciding whether every
    supported app knows it must fail here, not on a lock screen."""
    known = CATEGORIES_KNOWN_TO_SUPPORTED_APPS
    not_yet = CATEGORIES_NOT_YET_KNOWN_TO_SUPPORTED_APPS
    assert not known & not_yet
    assert known | not_yet == set(APPROVAL_CATEGORIES)


def test_a_background_push_carries_only_ids_and_the_badge() -> None:
    """Task 407: a wake-up names its event and ids, never any content."""
    payload = background_payload(
        "approval", badge=2, conversation_id="conv-1", approval_id="approval-1", run_id="run-1"
    )
    assert payload == {
        "aps": {"content-available": 1, "badge": 2},
        "kind": "background",
        "event": "approval",
        "conversation_id": "conv-1",
        "approval_id": "approval-1",
        "run_id": "run-1",
    }
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES


def test_a_background_push_omits_the_ids_and_badge_it_has_not_got() -> None:
    payload = background_payload("run_ended", conversation_id="conv-1", run_id="run-1")
    assert payload == {
        "aps": {"content-available": 1},
        "kind": "background",
        "event": "run_ended",
        "conversation_id": "conv-1",
        "run_id": "run-1",
    }


def test_with_badge_sets_the_badge_on_a_copy_of_the_payload() -> None:
    """Task 334: the badge rides in aps and leaves the built payload alone."""
    payload = standing_changed_payload("soul", "run-1", "conv-1")
    badged = with_badge(payload, 3)
    assert _aps(badged)["badge"] == 3
    assert "badge" not in _aps(payload)
    assert _alert(badged) == _alert(payload)
    assert badged["kind"] == payload["kind"] and badged["run_id"] == payload["run_id"]
    assert payload_size(badged) <= MAX_PAYLOAD_BYTES
    zero = with_badge(payload, 0)
    assert _aps(zero)["badge"] == 0
