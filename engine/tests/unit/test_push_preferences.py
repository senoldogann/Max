"""The push switches and the rule that keeps an approval push on (task 334)."""

from pathlib import Path

import pytest

from maxd.approvals.types import ApprovalRequest
from maxd.store import ConversationStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.push_preferences import (
    PUSH_KINDS,
    ApprovalWaitingError,
    PushPreferenceStore,
    UnknownPushKind,
    kind_of,
)


def _store(tmp_path: Path) -> PushPreferenceStore:
    return PushPreferenceStore(tmp_path / "maxd.sqlite3")


def _waiting_approval(tmp_path: Path) -> None:
    """A pending approval row that a run is waiting for."""
    database = tmp_path / "maxd.sqlite3"
    conversation = ConversationStore(database).create_conversation("Send the report")
    run = RunStore(database).create_run(conversation.id)
    opened = ApprovalStore(database).open(
        ApprovalRequest(
            run.id,
            "fixture_send",
            "send",
            "Send: Send the report",
            {},
            categories=("send",),
        )
    )
    assert opened is not None and opened.status == "pending"


def test_every_switch_is_on_in_a_new_store(tmp_path: Path) -> None:
    assert _store(tmp_path).read() == {kind: True for kind in PUSH_KINDS}


def test_a_saved_switch_is_remembered(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert store.set("blocked", False)["blocked"] is False
    assert store.enabled("blocked") is False
    assert store.enabled("finished") is True
    assert _store(tmp_path).read()["blocked"] is False


def test_an_approval_switch_cannot_turn_off_while_one_waits(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _waiting_approval(tmp_path)
    assert store.lock_reason("approval") == "approval_waiting"
    with pytest.raises(ApprovalWaitingError):
        store.set("approval", False)
    # The refusal wrote nothing: the switch stays on, and no row was saved.
    assert store.enabled("approval") is True
    assert store.lock_reason("finished") is None


def test_the_approval_switch_reads_on_while_one_waits(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert store.set("approval", False)["approval"] is False
    _waiting_approval(tmp_path)
    # A row saved while nothing waited never hides an approval that asks now.
    assert store.read()["approval"] is True
    assert store.enabled("approval") is True


def test_an_unknown_kind_has_no_switch() -> None:
    with pytest.raises(UnknownPushKind):
        kind_of("secret")
    for kind in PUSH_KINDS:
        assert kind_of(kind) == kind
