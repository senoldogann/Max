"""Pending skill cards use durable references independent of assistant completion."""

from collections.abc import Callable
from pathlib import Path

import pytest

from maxd.api.messages import message_responses
from maxd.api.run_stream import ToolLedger, keep_event
from maxd.json_types import JsonObject
from maxd.providers.base import Done, ToolCall, ToolResult
from maxd.store import ConversationStore, RunStore, initialize_database
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message, finish_chat_message

_OPAQUE_ID = "7f41657f445a42a2b95fa2fd37806eac7"


def test_skill_card_projection_is_optional_and_anchored_to_the_source_run(tmp_path: Path) -> None:
    db = tmp_path / "engine.sqlite3"
    initialize_database(db)
    convs = ConversationStore(db)
    chat = convs.create_conversation("Ordinary chat")
    run_id = accept_chat_message(
        db, chat.id, "Please make a reusable list format", "claude-subscription", "owner-message"
    )
    run = claim_next_chat_message(db, chat.id)
    assert run_id is not None and run is not None and run.id == run_id
    assert finish_chat_message(db, run, Done(), "Okay")
    owner, assistant = convs.list_messages(chat.id)

    def read(references: Callable[[str], dict[str, str]] | None = None) -> dict[str, JsonObject]:
        return {
            item.id: item.model_dump(mode="json")
            for item in message_responses(
                ConversationStore(db), RunStore(db), chat, {}, pending_skills=references
            )
        }

    assert all("skill_proposal" not in message for message in read().values())

    def pending(conversation_id: str) -> dict[str, str]:
        assert conversation_id == chat.id
        return {run.id: _OPAQUE_ID}

    projected = read(pending)
    assert projected[owner.id]["skill_proposal"] == {"proposal_id": _OPAQUE_ID}
    assert "skill_proposal" not in projected[assistant.id]
    assert "skill_proposal" not in read(lambda _: {})[owner.id]


@pytest.mark.parametrize("name", ["skill_propose", "browser_action_run"])
def test_skill_and_replay_tool_arguments_are_not_journaled(name: str) -> None:
    """The #419 merge with #412 must keep both event redaction paths."""
    event = ToolCall("tool-1", name, '{"value":"fixture-sensitive-value"}')
    assert keep_event(event) == ToolCall(event.id, event.name)


def test_skill_proposal_result_does_not_enter_history_digest() -> None:
    """The #419 / #445 merge must keep proposal text out of later prompt history."""
    ledger = ToolLedger(True)
    ledger.note_call(ToolCall("skill-1", "skill_propose"))
    ledger.note_result(ToolResult("skill-1", "fixture-private-proposal"))
    ledger.note_call(ToolCall("other-1", "browser_snapshot"))
    ledger.note_result(ToolResult("other-1", "ordinary result"))
    digest = ledger.digest()
    assert digest is not None
    assert "fixture-private-proposal" not in digest
    assert "ordinary result" in digest
