"""The conversation one run sends its provider, with the files it carries.

A run is answered from its own chat only: the turns up to and including the
message it answers, stopping before later waiting messages. Each turn's
attachments travel with it, newest turns first inside the per-run budget
(maxd.attachments.budget); a file the budget leaves out becomes a fenced
stub, so the model still learns it existed.
"""

import logging
from collections.abc import Sequence
from pathlib import Path

from maxd.attachments.budget import BudgetItem, plan_resend
from maxd.attachments.limits import MAX_PROMPT_BYTES
from maxd.attachments.records import AttachmentRecord, PromptAttachment
from maxd.providers.base import ChatMessage
from maxd.store import ConversationStore, Message
from maxd.store.attachments import AttachmentStore

log = logging.getLogger(__name__)


def chat_turns(messages: Sequence[Message], run_id: str) -> list[Message]:
    """The stored turns this run sees, ending with the message it answers.

    A waiting message stopped before its turn is history for the owner, not
    a prompt the provider should execute in a later turn, so it is skipped.
    """
    turns: list[Message] = []
    for message in messages:
        if message.run_id is not None and not message.run_started:
            continue
        turns.append(message)
        if message.run_id == run_id and message.role == "user":
            break
    return turns


def load_attachments(
    root: Path, records: Sequence[AttachmentRecord], included: frozenset[str]
) -> tuple[PromptAttachment, ...]:
    """One turn's files as the prompt sees them, with the content this run resends."""
    loaded: list[PromptAttachment] = []
    for record in records:
        data: bytes | None = None
        if record.id in included:
            try:
                data = (root / record.id).read_bytes()
            except FileNotFoundError:
                # The sweep deletes a row whose file is gone; until it runs,
                # the run sends the stub rather than stopping on a file the
                # owner cannot see anyway.
                log.warning(
                    "attachment_file_missing",
                    extra={"attachment_id": record.id, "kind": record.kind},
                )
        loaded.append(
            PromptAttachment(
                kind=record.kind,
                name=record.name,
                media_type=record.media_type,
                byte_size=record.byte_size,
                data=data,
            )
        )
    return tuple(loaded)


def chat_history(
    database_path: Path, attachments_root: Path, conversation_id: str, run_id: str
) -> list[ChatMessage]:
    """The provider prompt's history for a chat run, files and stubs included."""
    turns = chat_turns(ConversationStore(database_path).list_messages(conversation_id), run_id)
    by_message = AttachmentStore(database_path, attachments_root).by_message(conversation_id)
    if not turns:
        return []
    included = plan_resend(
        [
            [BudgetItem(record.id, record.byte_size) for record in by_message.get(turn.id, ())]
            for turn in turns
        ],
        len(turns) - 1,
        MAX_PROMPT_BYTES,
    )
    return [
        ChatMessage(
            role=turn.role,
            text=turn.text,
            attachments=load_attachments(attachments_root, by_message.get(turn.id, ()), included),
        )
        for turn in turns
    ]
