"""Pure logic for the Messages tools: times, message bodies, recipients, layout.

Everything here is a pure function over plain values, so it is unit-tested
against a synthetic ``chat.db`` without a Mac. The SQLite reads live in
``maxd.messages.store`` and the AppleScript send in ``maxd.messages.sender``.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Literal

#: Messages stores times as nanoseconds since 2001-01-01 UTC (macOS 10.13
#: and later; Max needs macOS 26).
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=UTC)
#: One message body in a result is cut to this many characters.
MAX_BODY_CHARS = 500
#: The newest chats a listing shows, and the messages one chat shows.
MAX_THREADS = 20
MAX_MESSAGES = 50

type RecipientKind = Literal["handle", "chat"]
#: The owner's own contact names for a handle; ``None`` when unknown.
#: Contact lookup (PR #514) plugs in here; until then every name is ``None``.
type NameLookup = Callable[[str], str | None]


@dataclass(frozen=True, slots=True)
class Message:
    sender: str
    from_me: bool
    sent_at: datetime
    text: str


@dataclass(frozen=True, slots=True)
class Thread:
    chat_id: str
    name: str
    participants: tuple[str, ...]
    messages: tuple[Message, ...]


@dataclass(frozen=True, slots=True)
class Recipient:
    kind: RecipientKind
    value: str


def apple_time(raw: int | None) -> datetime:
    """A ``message.date`` value as an aware UTC datetime."""
    return APPLE_EPOCH + timedelta(microseconds=(raw or 0) // 1000)


def apple_nanoseconds(moment: datetime) -> int:
    """``moment`` in ``message.date`` units, for a ``>=`` bound in a query."""
    delta = moment - APPLE_EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000_000 + delta.microseconds * 1000


def _length(blob: bytes, at: int) -> tuple[int, int] | None:
    """A typedstream length at ``at``: one byte, or 0x81/0x82 then 2/4 bytes."""
    if at >= len(blob):
        return None
    head = blob[at]
    if head == 0x81:
        return int.from_bytes(blob[at + 1 : at + 3], "little"), at + 3
    if head == 0x82:
        return int.from_bytes(blob[at + 1 : at + 5], "little"), at + 5
    return head, at + 1


def attributed_text(blob: bytes | None) -> str | None:
    """The plain string inside an ``attributedBody`` typedstream.

    Newer macOS often leaves ``message.text`` empty and keeps the body only
    here: an archived NSAttributedString whose first NSString holds the
    text after a ``+`` type tag and a length.
    """
    if not blob:
        return None
    marker = blob.find(b"NSString")
    if marker < 0:
        return None
    tag = blob.find(b"\x01+", marker)
    if tag < 0:
        return None
    found = _length(blob, tag + 2)
    if found is None:
        return None
    size, start = found
    if size <= 0 or start + size > len(blob):
        return None
    return blob[start : start + size].decode("utf-8", errors="replace")


def message_body(text: str | None, attributed: bytes | None) -> str:
    """The text a message shows, from either column; attachments-only read as such."""
    body = text if text else attributed_text(attributed)
    # U+FFFC stands where an attachment sits in the text.
    cleaned = (body or "").replace("\ufffc", "").strip()
    return cleaned or "(attachment or empty message)"


_PHONE = re.compile(r"\+?[0-9][0-9 ()\-.]{4,24}")
_EMAIL = re.compile(r"[^@\s;\"\\]{1,64}@[^@\s;\"\\]{1,190}\.[^@\s;\"\\]{2,63}")
_CHAT_ID = re.compile(r"(?:iMessage|SMS|RCS|any);[+-];[^\s;\"\\]{1,200}")


def parse_recipient(raw: str) -> Recipient:
    """A send target the model gave: a phone number, an email, or a chat id.

    A chat id is exactly as ``messages_read`` printed it. Anything else
    raises ``ValueError`` with a message the model can act on.
    """
    value = raw.strip()
    if _CHAT_ID.fullmatch(value):
        return Recipient("chat", value)
    if _EMAIL.fullmatch(value):
        return Recipient("handle", value.lower())
    if _PHONE.fullmatch(value):
        digits = re.sub(r"[ ()\-.]", "", value)
        if 5 <= len(digits.lstrip("+")) <= 15:
            return Recipient("handle", digits)
    raise ValueError(
        "to must be a phone number (+15551234567), an email address, or a chat id "
        "from messages_read."
    )


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _who(handle: str, names: NameLookup) -> str:
    name = names(handle)
    return f"{name} ({handle})" if name else handle


def format_threads(threads: Sequence[Thread], zone: tzinfo, names: NameLookup) -> str:
    """Chats newest first, each with its id, people and messages oldest first."""
    if not threads:
        return "No Messages chats found."
    blocks: list[str] = []
    for thread in threads:
        people = ", ".join(_who(handle, names) for handle in thread.participants) or "unknown"
        title = f' "{_clip(thread.name, 80)}"' if thread.name else ""
        lines = [f"Chat {thread.chat_id}{title} with {people}"]
        for message in thread.messages:
            when = message.sent_at.astimezone(zone).strftime("%Y-%m-%d %H:%M")
            who = "me" if message.from_me else _who(message.sender, names)
            lines.append(f"  [{when}] {who}: {_clip(message.text, MAX_BODY_CHARS)}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
