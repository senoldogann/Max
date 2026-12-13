"""The conversation one run sends its provider, with the files it carries.

A run is answered from its own chat only: the turns up to and including the
message it answers, stopping before later waiting messages. Only that
message's files are sent as content. An earlier message's files become a
fenced stub naming each file and its id: their content went with their own
message's run, and resending it on every turn would spend the owner's tokens
again (docs/composer-attachments.md, "Earlier turns").
"""

import logging
from collections.abc import Sequence
from pathlib import Path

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


def _prompt_attachment(record: AttachmentRecord, data: bytes | None) -> PromptAttachment:
    return PromptAttachment(
        id=record.id,
        kind=record.kind,
        name=record.name,
        media_type=record.media_type,
        byte_size=record.byte_size,
        data=data,
    )


def stub_attachments(records: Sequence[AttachmentRecord]) -> tuple[PromptAttachment, ...]:
    """An earlier message's files, named without their content."""
    return tuple(_prompt_attachment(record, None) for record in records)


def load_attachments(
    root: Path, records: Sequence[AttachmentRecord]
) -> tuple[PromptAttachment, ...]:
    """The answered message's files, with their content read from ``root``."""
    loaded: list[PromptAttachment] = []
    for record in records:
        data: bytes | None = None
        try:
            data = (root / record.id).read_bytes()
        except FileNotFoundError:
            # A claimed row outlives its file after a restore without the
            # attachments directory; the run sends a stub that says so.
            log.warning(
                "attachment_file_missing",
                extra={"attachment_id": record.id, "kind": record.kind},
            )
        loaded.append(_prompt_attachment(record, data))
    return tuple(loaded)


def chat_history(
    database_path: Path, attachments_root: Path, conversation_id: str, run_id: str
) -> list[ChatMessage]:
    """The provider prompt's history for a chat run, files and stubs included."""
    turns = chat_turns(ConversationStore(database_path).list_messages(conversation_id), run_id)
    by_message = AttachmentStore(database_path, attachments_root).by_message(conversation_id)
    latest = len(turns) - 1
    return [
        ChatMessage(
            role=turn.role,
            text=turn.text,
            attachments=(
                load_attachments(attachments_root, by_message.get(turn.id, ()))
                if position == latest
                else stub_attachments(by_message.get(turn.id, ()))
            ),
        )
        for position, turn in enumerate(turns)
    ]
