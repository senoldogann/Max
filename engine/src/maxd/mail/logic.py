"""Pure parsing and formatting of what the Mail scripts print.

Each script prints one JSON object. It is parsed strictly here, so a
changed Mail or a broken script becomes a typed error, never a guess.
Mail's words (senders, subjects, bodies) only ever travel to the model
inside the fence the tool builds; nothing here logs them.
"""

from dataclasses import dataclass
from datetime import datetime, tzinfo

from pydantic import BaseModel, ConfigDict, ValidationError

from maxd.mail.refs import (
    MAX_REF_SENDER,
    MAX_REF_SUBJECT,
    MailRef,
    MailScope,
    clean_message_id,
    encode_ref,
    header_message_ids,
)
from maxd.rich_items import MAX_MAIL_ADDRESS, MAX_MAIL_RECIPIENTS, MAX_MAIL_SENDER

#: osascript error numbers the tools name for the owner.
NOT_AUTHORIZED = -1743
APP_NOT_RUNNING = -600
CONNECTION_INVALID = -609
EVENT_TIMED_OUT = -1712

NOT_ALLOWED = (
    "Max may not control Mail yet. Allow MaxAgent to control Mail in System Settings > "
    "Privacy & Security > Automation."
)
NOT_RESPONDING = "Mail is not responding. Open Mail and try again."
TIMED_OUT = "Mail took too long to answer. Try again."
UNREADABLE = "Mail could not be read. Check that Mail is set up on this Mac."


class MailError(RuntimeError):
    """Mail refused or failed; the message is fixed text, never Mail's own."""


def script_error(number: int | None) -> MailError:
    """The owner-facing error for an osascript failure, by its number only."""
    if number == NOT_AUTHORIZED:
        return MailError(NOT_ALLOWED)
    if number in (APP_NOT_RUNNING, CONNECTION_INVALID):
        return MailError(NOT_RESPONDING)
    if number == EVENT_TIMED_OUT:
        return MailError(TIMED_OUT)
    return MailError(UNREADABLE)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _SearchRow(_Strict):
    message_id: str
    subject: str
    sender: str
    received: str | None
    unread: bool


class _SearchOut(_Strict):
    messages: list[_SearchRow]
    total: int


class _ReadOut(_Strict):
    found: bool
    sender: str = ""
    to: list[str] = []
    cc: list[str] = []
    subject: str = ""
    received: str | None = None
    body: str = ""


class _DraftOut(_Strict):
    ok: bool
    reason: str = ""
    message_id: str | None = None
    subject: str = ""
    to: list[str] = []


class _ReplyRow(_Strict):
    message_id: str
    in_reply_to: str
    references: str
    sender: str
    subject: str
    received: str | None


class _RepliesOut(_Strict):
    running: bool
    messages: list[_ReplyRow] = []
    truncated: bool = False


class _ReplyRecipientsOut(_Strict):
    found: bool
    sender: str = ""
    reply_to: str = ""
    cc: list[str] = []


@dataclass(frozen=True, slots=True)
class MailSummary:
    ref: MailRef
    sender: str
    subject: str
    received: datetime | None
    unread: bool


@dataclass(frozen=True, slots=True)
class MailMessage:
    sender: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    subject: str
    received: datetime | None
    body: str


@dataclass(frozen=True, slots=True)
class SavedDraft:
    #: The draft's own Message-ID, when Mail showed it in Drafts in time.
    message_id: str | None
    subject: str
    to: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class IncomingReply:
    message_id: str
    #: Every Message-ID the reply's In-Reply-To and References name.
    refers_to: tuple[str, ...]
    sender: str
    subject: str
    received: datetime | None


@dataclass(frozen=True, slots=True)
class ReplyRecipients:
    """The original message's sender, Reply-To and Cc for a reply card."""

    sender: str
    reply_to: str
    cc: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReplyScan:
    """One scan of a sweep window.

    ``truncated`` is set when the window held more messages than one call
    returns; the sweep then pages through it in halves, so no message in
    the window goes unscanned (review-522-r2, finding 4).
    """

    messages: tuple[IncomingReply, ...]
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class SearchResult:
    messages: tuple[MailSummary, ...]
    total: int


def _moment(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _parsed[M: BaseModel](model: type[M], stdout: str) -> M:
    try:
        return model.model_validate_json(stdout.strip() or "{}")
    except ValidationError:
        raise MailError(UNREADABLE) from None


def parse_search(stdout: str, scope: MailScope) -> SearchResult:
    out = _parsed(_SearchOut, stdout)
    found: list[MailSummary] = []
    for row in out.messages:
        message_id = clean_message_id(row.message_id)
        if message_id is None:
            continue
        found.append(
            MailSummary(
                MailRef(
                    scope,
                    message_id,
                    row.sender[:MAX_REF_SENDER],
                    row.subject[:MAX_REF_SUBJECT],
                ),
                row.sender,
                row.subject,
                _moment(row.received),
                row.unread,
            )
        )
    return SearchResult(tuple(found), max(out.total, len(found)))


def parse_read(stdout: str) -> MailMessage | None:
    """The message, or ``None`` when Mail no longer has it."""
    out = _parsed(_ReadOut, stdout)
    if not out.found:
        return None
    return MailMessage(
        out.sender, tuple(out.to), tuple(out.cc), out.subject, _moment(out.received), out.body
    )


def parse_draft(stdout: str) -> SavedDraft | None:
    """The saved draft, or ``None`` when the message to reply to is gone."""
    out = _parsed(_DraftOut, stdout)
    if not out.ok:
        if out.reason == "not_found":
            return None
        raise MailError(UNREADABLE)
    message_id = clean_message_id(out.message_id) if out.message_id else None
    return SavedDraft(message_id, out.subject, tuple(out.to))


def parse_reply_recipients(stdout: str) -> ReplyRecipients | None:
    """The original's sender, Reply-To and Cc, or ``None`` when it is gone.

    Bounded like the mail card fields before it reaches the card (review-522-r3).
    """
    out = _parsed(_ReplyRecipientsOut, stdout)
    if not out.found:
        return None
    return ReplyRecipients(
        out.sender[:MAX_MAIL_SENDER],
        out.reply_to[:MAX_MAIL_ADDRESS],
        tuple(address[:MAX_MAIL_ADDRESS] for address in out.cc[:MAX_MAIL_RECIPIENTS]),
    )


def parse_replies(stdout: str) -> ReplyScan | None:
    """Candidate replies, or ``None`` when Mail is not running."""
    out = _parsed(_RepliesOut, stdout)
    if not out.running:
        return None
    replies: list[IncomingReply] = []
    for row in out.messages:
        message_id = clean_message_id(row.message_id)
        if message_id is None:
            continue
        refers = header_message_ids(f"{row.in_reply_to} {row.references}")
        replies.append(
            IncomingReply(message_id, refers, row.sender, row.subject, _moment(row.received))
        )
    return ReplyScan(tuple(replies), out.truncated)


def _when(moment: datetime | None, zone: tzinfo) -> str:
    return moment.astimezone(zone).strftime("%Y-%m-%d %H:%M") if moment else "unknown date"


def _flat(text: str) -> str:
    """One header value on one line: a newline in a stranger's subject or
    name could otherwise forge a result line or a header (review-522-r1)."""
    return " ".join(text.split())


def format_search(result: SearchResult, zone: tzinfo) -> str:
    if not result.messages:
        return "No messages matched."
    lines = [
        f"{len(result.messages)} of {result.total} matching messages, newest first."
        " Pass a ref to mail_read."
    ]
    for item in result.messages:
        flag = " | unread" if item.unread else ""
        lines.append(
            f"- ref {encode_ref(item.ref)} | {_when(item.received, zone)}"
            f" | from {_flat(item.sender)} | subject {_flat(item.subject) or '(no subject)'}{flag}"
        )
    return "\n".join(lines)


def format_message(message: MailMessage, zone: tzinfo) -> str:
    head = [
        f"From: {_flat(message.sender)}",
        f"To: {_flat(', '.join(message.to))}",
    ]
    if message.cc:
        head.append(f"Cc: {_flat(', '.join(message.cc))}")
    head.append(f"Date: {_when(message.received, zone)}")
    head.append(f"Subject: {_flat(message.subject) or '(no subject)'}")
    return "\n".join(head) + "\n\n" + message.body.strip()
