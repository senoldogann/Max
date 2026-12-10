"""The three APNs payloads, the word-boundary cut and the size limit."""

from typing import cast

from maxd.json_types import JsonObject
from maxd.notify.payloads import (
    APPROVAL_CATEGORY,
    MAX_PAYLOAD_BYTES,
    approval_payload,
    blocked_payload,
    cut_on_word,
    finished_payload,
    payload_size,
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


def test_an_approval_is_actionable_and_names_its_id() -> None:
    payload = approval_payload("approval-1", "Send: Send reply to Ada")
    assert payload["approval_id"] == "approval-1"
    assert _aps(payload)["category"] == APPROVAL_CATEGORY
    assert _alert(payload)["body"] == "Send: Send reply to Ada"
    assert _aps(payload)["sound"] == "default"


def test_a_long_summary_is_cut_and_stays_inside_the_size_limit() -> None:
    payload = approval_payload("approval-1", "çok uzun bir özet " * 500)
    body = _alert(payload)["body"]
    assert isinstance(body, str) and body.endswith("…")
    assert "\n" not in body
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES


def test_a_finished_run_carries_its_title_and_opens_the_chat() -> None:
    payload = finished_payload("run-1", "conv-1", "Check the inbox", "Checked 3 messages.")
    assert (payload["run_id"], payload["conversation_id"]) == ("run-1", "conv-1")
    assert _alert(payload)["title"] == "Check the inbox"
    assert _alert(payload)["body"] == "Checked 3 messages."
    assert "category" not in _aps(payload)


def test_a_blocked_run_names_the_run_and_keeps_the_message() -> None:
    payload = blocked_payload("run-1", "The five-hour limit is used up.")
    assert payload["run_id"] == "run-1"
    assert _alert(payload)["title"] == "Max is blocked"
    assert _alert(payload)["body"] == "The five-hour limit is used up."
    assert payload_size(payload) <= MAX_PAYLOAD_BYTES
