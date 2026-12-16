"""Cutting a chat back to one turn and recording the run that answers it.

Editing an owner message or asking for another answer rewrites the chat
from that turn: every later message is deleted with the attachments it
claimed (their rows in the same transaction, their files unlinked after
the commit, as deleting the whole conversation does), the cut runs stay in
``runs`` with their events (Activity keeps the record of what Max did),
and one fresh queued run answers the kept turn. Providers receive the
stored history on every run and keep no session between them, so the cut
is the whole of the provider-side reset; nothing else has to be reset.

The cut and the new run share one ``BEGIN IMMEDIATE`` transaction, so a
send accepted meanwhile either refuses this revision or lands after it.

Turns are cut in transcript order, not insert order (task 566): a
scheduled turn queued behind a running owner question is inserted
before that question's reply but placed after it, so a reply resolves
its owner message through their shared ``run_id`` and the cut takes
every later turn with it. A scheduled turn and its reply cannot be
revised at all: asking them again would relaunch the schedule's prompt
as an owner run, with the chat's model and effort instead of its own.
That holds for a legacy prompt stored before the link existed (version
22, in its own scheduled conversation): it is recognised by the Feed's
narrow match, a scheduled run in the same conversation at the prompt's
exact ``created_at``, while a genuine owner follow-up in that
conversation stays revisable.

Asking a reply again carries every owner message that steered into
the old run (task 340) into the new one, in order: their
``steered_into`` moves with the turn, so the provider is asked the
question and the corrections together and the new answer lands after
them, not before them.

A Mail reply notice (task 612) answers no run, so it is refused (task
767). The cut must keep the owner message: an owner inside the cut, or
an owner row the new run does not claim exactly once, rolls back.
"""

import logging
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.attachments.thumbnails import clear_thumbnails
from maxd.schedules.models import ApprovalMode
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect, initialize_database
from maxd.store.media import card_media_ids, delete_orphaned_media
from maxd.store.message_drafts import cuts_sending_draft, delete_cut_drafts
from maxd.store.run_resume import resume_origins_in, resume_root
from maxd.store.transcript_order import Link, interleave

logger = logging.getLogger(__name__)

#: The row a revision targets: its rowid in the chat's insert order, its
#: wire id, role, the run it belongs to, its kind, and that run's
#: schedule when the turn is a scheduled one.
type _TargetRow = tuple[int, str, str, str | None, str | None, str | None]

#: One transcript row, for placing turns as ``list_messages`` places them:
#: rowid, wire id, role, created-at, run id and the run it steered into.
type _TranscriptRow = tuple[int, str, str, str, str | None, str | None]


class ChatBusy(Exception):
    """A queued or running run still owns this chat; nothing was written."""


class MessageNotFound(Exception):
    """No message has this id in this conversation."""


class NotRevisable(Exception):
    """The message is not the kind of turn this revision can cut."""


def revise_message(
    path: Path,
    attachments_root: Path,
    conversation_id: str,
    message_id: str,
    text: str | None,
    provider: str,
    media_root: Path | None,
) -> str | None:
    """Cut ``conversation_id`` back to ``message_id`` and start its answer.

    With ``text`` the owner's message is replaced and everything after it is
    deleted. Without it the turn is asked again: an owner message keeps its
    text and loses its reply and later turns, and a reply is deleted with
    everything after it, leaving the owner turn it answered.

    Returns the new run's id, or ``None`` when the chat does not exist.
    Raises ``ChatBusy`` while a run is in flight, ``MessageNotFound`` for an
    id this chat does not have and ``NotRevisable`` for a turn this kind of
    revision cannot cut.

    A stored card picture (task 769) that only the cut messages referenced
    loses its ``media`` row in the same transaction and its file under
    ``media_root`` after the commit, like a deleted conversation's pictures;
    a picture a kept message still names stays.
    """
    initialize_database(path)
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        mode = _conversation_mode(db, conversation_id)
        if mode is None:
            return None
        if _has_run_in_flight(db, conversation_id):
            raise ChatBusy("this chat has a reply in flight")
        target = _target(db, conversation_id, message_id)
        if target is None:
            raise MessageNotFound(message_id)
        owner_id, cut_ids, carry_from = _cut(db, conversation_id, target, text)
        if cuts_sending_draft(db, conversation_id, (*cut_ids, owner_id)):
            raise ChatBusy("this turn has a message being sent")
        _clear_stale_history_summary(db, conversation_id, cut_ids, message_id if text else None)
        media_ids = _cut_media_ids(db, cut_ids)
        delete_cut_drafts(db, conversation_id, cut_ids, owner_id)
        attachment_ids = _delete(db, cut_ids)
        media_files = delete_orphaned_media(db, media_ids, exclude_conversation=None)
        if text is not None:
            _replace_text(db, message_id, text)
        run_id = uuid4().hex
        db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, approval_mode, provider,"
            " kind) VALUES (?, ?, 'queued', ?, ?, ?, 'chat')",
            (run_id, conversation_id, datetime.now(UTC).isoformat(), mode, provider),
        )
        claimed = db.execute(
            "UPDATE messages SET run_id = ? WHERE id = ? AND conversation_id = ?",
            (run_id, owner_id, conversation_id),
        ).rowcount
        if claimed != 1:
            # Raising inside the transaction rolls back the cut and the run.
            raise NotRevisable("there is no message to ask again")
        if carry_from is not None:
            # The steered corrections answered with this turn move to
            # the new run; only ones whose message survived the cut.
            db.execute(
                "UPDATE runs SET steered_into = ? WHERE steered_into = ?"
                " AND conversation_id = ?"
                " AND EXISTS (SELECT 1 FROM messages"
                " WHERE messages.run_id = runs.id AND messages.role = 'user')",
                (run_id, carry_from, conversation_id),
            )
    _unlink_attachments(attachments_root, attachment_ids)
    _unlink_media(media_root, media_files)
    logger.info(
        "message_revised",
        extra={
            "conversation_id": conversation_id,
            "message_id": message_id,
            "run_id": run_id,
            "kind": "edit" if text is not None else "again",
        },
    )
    return run_id


def _conversation_mode(db: sqlite3.Connection, conversation_id: str) -> ApprovalMode | None:
    """The chat's approval mode, or ``None`` when the chat is gone."""
    row = cast(
        "tuple[ApprovalMode] | None",
        db.execute(
            "SELECT approval_mode FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone(),
    )
    return None if row is None else row[0]


def _has_run_in_flight(db: sqlite3.Connection, conversation_id: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM runs WHERE conversation_id = ? AND status IN ('queued', 'running')",
        (conversation_id,),
    ).fetchone()
    return row is not None


def _target(db: sqlite3.Connection, conversation_id: str, message_id: str) -> _TargetRow | None:
    return cast(
        "_TargetRow | None",
        db.execute(
            "SELECT m.rowid, m.id, m.role, m.run_id, m.kind, r.schedule_id"
            " FROM messages m LEFT JOIN runs r ON r.id = m.run_id"
            " WHERE m.id = ? AND m.conversation_id = ?",
            (message_id, conversation_id),
        ).fetchone(),
    )


def _cut(
    db: sqlite3.Connection, conversation_id: str, target: _TargetRow, text: str | None
) -> tuple[str, tuple[str, ...], str | None]:
    """The owner message, the ids the cut deletes, and the old run whose
    steered messages the new run carries (``None`` when there are none
    to carry: an edit, or asking the owner message itself again, cuts
    the corrections with the reply as it always has).

    An owner message is kept, so everything after it in transcript order
    goes: its reply and every later turn, including a scheduled turn
    that queued behind it and was inserted before its reply. A reply
    goes with the turns after it, and the answer is asked again for
    the owner message it answered, resolved through their shared run.
    Either way the resolved owner message is checked: a scheduled turn,
    linked or legacy, cannot be revised through any route.
    """
    rowid, message_id, role, run_id, kind, schedule_id = target
    if kind == "scheduled_event" or schedule_id is not None:
        raise NotRevisable("a scheduled message cannot be edited or asked again")
    if text is not None and role != "user":
        raise NotRevisable("only your own message can be edited")
    notices = _mail_notices(db, conversation_id)
    if message_id in notices:
        raise NotRevisable("there is no message to ask again")
    transcript = [id_ for id_ in _transcript_ids(db, conversation_id) if id_ not in notices]
    if role == "user":
        _refuse_scheduled_owner(db, conversation_id, message_id)
        return message_id, tuple(transcript[transcript.index(message_id) + 1 :]), None
    if run_id is None and _is_mail_notice(db, message_id):
        raise NotRevisable("a notice cannot be asked again")
    owner = _owner_of_reply(db, conversation_id, rowid, run_id)
    if owner is None:
        raise NotRevisable("there is no message to ask again")
    _refuse_scheduled_owner(db, conversation_id, owner)
    cut_ids = tuple(transcript[transcript.index(message_id) :])
    if owner in cut_ids:
        raise NotRevisable("there is no message to ask again")
    return owner, cut_ids, run_id


def _is_mail_notice(db: sqlite3.Connection, message_id: str) -> bool:
    """Whether the message is a Mail reply notice (task 612): it carries a
    ``mail_reply`` item and answers no run, so no turn stands behind it."""
    row = db.execute(
        "SELECT 1 FROM messages m WHERE m.id = ? AND json_valid(m.items_json)"
        " AND EXISTS (SELECT 1 FROM json_each(m.items_json)"
        " WHERE json_extract(value, '$.type') = 'mail_reply')",
        (message_id,),
    ).fetchone()
    return row is not None


def _mail_notices(db: sqlite3.Connection, conversation_id: str) -> set[str]:
    """The chat's routed Mail reply notices, which no cut removes: a reply
    is delivered once, and it now places after the turn that drafted it
    (task 735), where it used to sit above every turn and escape the cut."""
    rows = cast(
        "list[tuple[str]]",
        db.execute(
            "SELECT m.id FROM messages m WHERE m.conversation_id = ? AND m.run_id IS NULL"
            " AND m.role = 'assistant' AND json_valid(m.items_json) AND EXISTS (SELECT 1"
            " FROM json_each(m.items_json) j WHERE json_extract(j.value, '$.type') = 'mail_reply')",
            (conversation_id,),
        ).fetchall(),
    )
    return {row[0] for row in rows}


def _refuse_scheduled_owner(db: sqlite3.Connection, conversation_id: str, owner_id: str) -> None:
    """Refuse revising a scheduled turn, however it was resolved.

    A linked turn names itself: kind ``scheduled_event``, or a run with
    a schedule. A legacy prompt (version 22) names neither, so it is
    matched the narrow way the Feed matches its title: an unlinked,
    kindless user message in a ``schedule`` conversation whose exact
    ``created_at`` a scheduled run in that conversation shares. A
    genuine owner follow-up is linked to its own run and never matches.
    """
    row = cast(
        "tuple[str | None, str | None, str, str | None, str] | None",
        db.execute(
            "SELECT m.kind, m.run_id, m.created_at, r.schedule_id, c.kind"
            " FROM messages m"
            " LEFT JOIN runs r ON r.id = m.run_id"
            " JOIN conversations c ON c.id = m.conversation_id"
            " WHERE m.id = ? AND m.conversation_id = ?",
            (owner_id, conversation_id),
        ).fetchone(),
    )
    if row is None:
        raise NotRevisable("there is no message to ask again")
    kind, run_id, created_at, schedule_id, conversation_kind = row
    if kind == "scheduled_event" or schedule_id is not None:
        raise NotRevisable("a scheduled message cannot be edited or asked again")
    if conversation_kind != "schedule" or kind is not None or run_id is not None:
        return
    legacy = db.execute(
        "SELECT 1 FROM runs WHERE conversation_id = ? AND schedule_id IS NOT NULL"
        " AND created_at = ?",
        (conversation_id, created_at),
    ).fetchone()
    if legacy is not None:
        raise NotRevisable("a scheduled message cannot be edited or asked again")


def _owner_of_reply(
    db: sqlite3.Connection, conversation_id: str, rowid: int, run_id: str | None
) -> str | None:
    """The owner message a reply answered.

    A linked reply names its run, and that run's user message is the
    turn, wherever other turns were inserted around it. Only an
    unlinked reply (stored before replies carried their run) falls
    back to the nearest owner message above it in insert order.
    """
    if run_id is None:
        return _owner_before(db, conversation_id, rowid)
    answered = resume_root(resume_origins_in(db, conversation_id), run_id)
    row = cast(
        "tuple[str] | None",
        db.execute(
            "SELECT id FROM messages WHERE conversation_id = ? AND role = 'user' AND run_id = ?",
            (conversation_id, answered),
        ).fetchone(),
    )
    return None if row is None else row[0]


def _owner_before(db: sqlite3.Connection, conversation_id: str, rowid: int) -> str | None:
    """The nearest owner message above ``rowid``, for an unlinked reply."""
    row = cast(
        "tuple[str] | None",
        db.execute(
            "SELECT id FROM messages WHERE conversation_id = ? AND role = 'user'"
            " AND rowid < ? ORDER BY rowid DESC LIMIT 1",
            (conversation_id, rowid),
        ).fetchone(),
    )
    return None if row is None else row[0]


def _transcript_ids(db: sqlite3.Connection, conversation_id: str) -> list[str]:
    """The chat's message ids in transcript order.

    The placement ``ConversationStore.list_messages`` shows the owner:
    each linked turn by its owner message's row, unlinked messages
    among them by creation time (task 735), a steered message between the turn it
    joined and that turn's reply. The cut follows this order, so a
    turn inserted early but placed late is cut with the later turns.
    """
    rows = cast(
        "list[_TranscriptRow]",
        db.execute(
            "SELECT m.rowid, m.id, m.role, m.created_at, m.run_id, r.steered_into"
            " FROM messages m LEFT JOIN runs r ON r.id = m.run_id"
            " WHERE m.conversation_id = ? ORDER BY m.created_at, m.id",
            (conversation_id,),
        ).fetchall(),
    )
    owner_row = {row[4]: row[0] for row in rows if row[2] == "user" and row[4] is not None}
    origins = resume_origins_in(db, conversation_id)

    def placement(row: _TranscriptRow) -> Link:
        if row[5] is not None and row[5] in owner_row:
            return (owner_row[row[5]], 1)
        answering = resume_root(origins, row[4]) if row[4] is not None else None
        owner = owner_row.get(answering) if answering is not None else None
        if owner is None:
            return None
        return (owner, 2 if row[2] != "user" else 0)

    owner_stamps = {row[0]: (row[3], row[1]) for row in rows if row[2] == "user"}
    ordered = interleave(rows, placement, lambda row: (row[3], row[1]), owner_stamps)
    return [row[1] for row in ordered]


def _unlink_attachments(root: Path, attachment_ids: list[str]) -> None:
    """Unlink cut attachment files after the commit, never raising (task 726).

    A failed unlink leaves a file with no row; the upload sweep takes it later.
    The edit and its queued run must still return and dispatch.
    """
    for attachment_id in attachment_ids:
        try:
            (root / attachment_id).unlink(missing_ok=True)
            clear_thumbnails(root, attachment_id)
        except OSError as error:
            logger.warning(
                "attachment_cleanup_failed",
                extra={"attachment_id": attachment_id, "error": str(error)},
            )


def _unlink_media(root: Path | None, names: list[str]) -> None:
    """Unlink cut card pictures after the commit, never raising.

    Without a root the rows are gone and the media store's orphan sweep takes
    the files later, as deleting a whole conversation does.
    """
    if root is None:
        return
    for name in names:
        try:
            (root / name).unlink(missing_ok=True)
        except OSError as error:
            logger.warning(
                "media_cleanup_failed",
                extra={"file": name, "error": str(error)},
            )


def _cut_media_ids(db: sqlite3.Connection, message_ids: tuple[str, ...]) -> set[str]:
    """The stored card pictures the cut messages name, snapshot before delete."""
    if not message_ids:
        return set()
    placeholders = ", ".join("?" for _ in message_ids)
    rows = db.execute(
        f"SELECT items_json FROM messages WHERE id IN ({placeholders}) AND items_json IS NOT NULL",
        message_ids,
    ).fetchall()
    return card_media_ids(row[0] for row in rows)


def _delete(db: sqlite3.Connection, message_ids: tuple[str, ...]) -> list[str]:
    """Delete the cut messages and their attachment rows; return the
    attachment ids whose files the caller unlinks after the commit.

    Attachment rows reference their message, so they go first, in the
    same transaction (the #375 review, t3 message 3740: leaving them
    failed every edit or ask-again above an attached message on the
    foreign key).
    """
    if not message_ids:
        return []
    placeholders = ", ".join("?" for _ in message_ids)
    rows = cast(
        "list[tuple[str]]",
        db.execute(
            f"SELECT id FROM attachments WHERE message_id IN ({placeholders})", message_ids
        ).fetchall(),
    )
    db.execute(f"DELETE FROM attachments WHERE message_id IN ({placeholders})", message_ids)
    db.execute(f"DELETE FROM messages WHERE id IN ({placeholders})", message_ids)
    return [row[0] for row in rows]


def _replace_text(db: sqlite3.Connection, message_id: str, text: str) -> None:
    folded, turkish = search_keys(text)
    db.execute(
        "UPDATE messages SET text = ?, search_text = ?, search_text_tr = ? WHERE id = ?",
        (text, folded, turkish, message_id),
    )


def _clear_stale_history_summary(
    db: sqlite3.Connection,
    conversation_id: str,
    cut_ids: tuple[str, ...],
    edited_id: str | None,
) -> None:
    """Drop the folded history summary when the cut reaches into it (task 338).

    The summary covers every turn up to its watermark message. A cut that
    deletes the watermark, or an edit of a message the summary already
    folded, would leave it describing turns that no longer read that way;
    the next run refolds from the kept turns instead. Transcript order
    (task 566) decides what the summary covers, as it decides the cut.
    """
    row = cast(
        "tuple[str | None] | None",
        db.execute(
            "SELECT history_summary_through FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone(),
    )
    watermark = None if row is None else row[0]
    if watermark is None:
        return
    stale = watermark in cut_ids
    if not stale and edited_id is not None:
        transcript = _transcript_ids(db, conversation_id)
        stale = (
            edited_id in transcript
            and watermark in transcript
            and transcript.index(edited_id) <= transcript.index(watermark)
        )
    if stale:
        db.execute(
            "UPDATE conversations SET history_summary = NULL, history_summary_through = NULL"
            " WHERE id = ?",
            (conversation_id,),
        )
