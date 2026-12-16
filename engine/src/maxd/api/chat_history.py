"""The conversation one run sends its provider, with the files it carries.

A run is answered from its own chat only: the turns up to and including the
message it answers, plus the corrections that steered into it (they sit
between the question and its answer, and a regenerated reply carries them),
stopping before later waiting messages. Only those messages' files are sent
as content. An earlier message's files become a
fenced stub naming each file and its id: their content went with their own
message's run, and resending it on every turn would spend the owner's tokens
again (docs/composer-attachments.md, "Earlier turns"). Earlier turns also
carry their tool digest, folding into the stored summary past the history
budget (task 338).
"""

import logging
from collections.abc import Sequence
from pathlib import Path

from maxd.agent.history import HistoryTurn, build_history
from maxd.attachments.records import AttachmentRecord, PromptAttachment
from maxd.providers.base import ChatMessage
from maxd.store import ConversationStore, Message
from maxd.store.attachments import AttachmentStore
from maxd.store.history import read_history_summary, store_history_summary
from maxd.store.reply_quotes import new_nonce, prompt_text
from maxd.store.run_resume import resume_origins, resume_root
from maxd.turn_location import decode_location

log = logging.getLogger(__name__)


def chat_turns(messages: Sequence[Message], run_id: str) -> list[Message]:
    """The stored turns this run sees, ending with the message it answers.

    A waiting message stopped before its turn is history for the owner, not
    a prompt the provider should execute in a later turn, so it is skipped.
    Past this run's own message, only the corrections that steered into it
    belong to its input; a later queued turn stays out.
    """
    turns: list[Message] = []
    reached = False
    for message in messages:
        if message.run_id is not None and not message.run_started:
            continue
        if reached and message.steered_into != run_id:
            break
        turns.append(message)
        if message.run_id == run_id and message.role == "user":
            reached = True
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
    """The answered message's files, with their content read from ``root``.

    A video's bytes are never read: no provider receives them (task 574),
    and reading up to 200 MiB into memory to throw it away would tax every
    run that answers, resumes or replays the message. It travels as the
    same stub an earlier message's file does, with ``data`` null.
    """
    loaded: list[PromptAttachment] = []
    for record in records:
        if record.kind == "video":
            loaded.append(_prompt_attachment(record, None))
            continue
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
    """The provider prompt's history for a chat run, files and stubs included.

    Earlier turns carry their tool digest, and past the history budget the
    oldest fold into the conversation's stored summary (task 338); a fold
    is stored before the run starts, so the next run reuses it instead of
    folding the same turns again. A folded turn's files fold as their
    stubs in the summary, so a video the owner sent is still named —
    and still marked unwatched — after its turn leaves the verbatim tail.
    """
    messages = ConversationStore(database_path).list_messages(conversation_id)
    by_id = {message.id: message for message in messages}
    # A resume run (task 333) answers the original run's owner message,
    # so that message's files go as content, not stubs.
    answered = resume_root(resume_origins(database_path, conversation_id), run_id)
    by_message = AttachmentStore(database_path, attachments_root).by_message(conversation_id)
    nonce = new_nonce()
    history_turns = [
        # The message this run answers carries its files and, when it is
        # a reply, the quote of what it replies to (task 641).
        HistoryTurn(
            turn.id,
            turn.role,
            prompt_text(turn, by_id, nonce) if current else turn.text,
            turn.tool_digest,
            (
                load_attachments(attachments_root, by_message.get(turn.id, ()))
                if current
                else stub_attachments(by_message.get(turn.id, ()))
            ),
            current,
            decode_location(turn.location_json),
        )
        for turn in chat_turns(messages, run_id)
        for current in [
            (turn.run_id == answered and turn.role == "user")
            or turn.steered_into in (run_id, answered)
        ]
    ]
    summary, through = read_history_summary(database_path, conversation_id)
    window = build_history(history_turns, summary, through)
    if window.folded:
        store_history_summary(
            database_path, conversation_id, window.summary, window.summary_through
        )
    return window.messages


def current_chat_attachments(
    database_path: Path, attachments_root: Path, conversation_id: str, run_id: str
) -> tuple[PromptAttachment, ...]:
    """The files the message this run answers carried, with their content.

    The Go run plan sends only that one message, never the history
    :func:`chat_history` built, so it needs that message's files on their
    own: a text file then travels fenced and an image or PDF the provider
    cannot read errors, instead of either being silently dropped.
    """
    messages = ConversationStore(database_path).list_messages(conversation_id)
    current = next(
        (message for message in messages if message.run_id == run_id and message.role == "user"),
        None,
    )
    if current is None:
        return ()
    records = AttachmentStore(database_path, attachments_root).by_message(conversation_id)
    return load_attachments(attachments_root, records.get(current.id, ()))
