"""Opaque message references and Message-ID hygiene, all pure.

A search hands the model one ``ref`` per message; ``mail_read`` and a
reply draft take it back. The ref names the unified mailbox it was found
in and the message's RFC 5322 Message-ID, base64url-encoded so the model
copies one token instead of composing a lookup. Nothing here touches Mail.
"""

import base64
import binascii
import json
import re
from dataclasses import dataclass
from typing import Literal, cast

type MailScope = Literal["inbox", "sent", "drafts"]

SCOPES: tuple[MailScope, ...] = ("inbox", "sent", "drafts")
_PREFIX = "m1."
#: RFC 5322 caps a line at 998 characters; a Message-ID is one header.
MAX_MESSAGE_ID = 998
#: Sender and subject copied into a ref from the search result, bounded like
#: the mail cards (review-522-r3, finding 2).
MAX_REF_SENDER = 200
MAX_REF_SUBJECT = 200
#: A ref token stays under the tools' schema bound and a bounded payload.
MAX_REF_CHARS = 4096
_MESSAGE_ID = re.compile(r"[\x21-\x7e]+\Z")
_BRACKETED = re.compile(r"<([^<>\s]+)>")


@dataclass(frozen=True, slots=True)
class MailRef:
    scope: MailScope
    message_id: str
    sender: str = ""
    subject: str = ""


def clean_message_id(raw: str) -> str | None:
    """A Message-ID without its angle brackets, or ``None`` when unusable.

    Printable ASCII only, no spaces and no brackets inside: what Mail
    reports, never anything a lookup could be confused by.
    """
    value = raw.strip()
    if value.startswith("<") and value.endswith(">"):
        value = value[1:-1]
    if not value or len(value) > MAX_MESSAGE_ID or "<" in value or ">" in value:
        return None
    return value if _MESSAGE_ID.match(value) else None


def header_message_ids(value: str) -> tuple[str, ...]:
    """Every bracketed Message-ID in an In-Reply-To or References value."""
    found: list[str] = []
    for token in _BRACKETED.findall(value):
        cleaned = clean_message_id(token)
        if cleaned is not None and cleaned not in found:
            found.append(cleaned)
    return tuple(found)


def _encode(fields: list[str]) -> str:
    payload = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    token = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    return _PREFIX + token


def encode_ref(ref: MailRef) -> str:
    token = _encode([ref.scope, ref.message_id, ref.sender, ref.subject])
    if len(token) <= MAX_REF_CHARS:
        return token
    # Escaping a full-length id, sender and subject can outgrow the schema
    # bound; the two-field ref still names the message (review-522-r3).
    return _encode([ref.scope, ref.message_id])


def decode_ref(text: str) -> MailRef | None:
    """The ref ``encode_ref`` made, or ``None`` for anything else."""
    if not text.startswith(_PREFIX) or len(text) > MAX_REF_CHARS:
        return None
    token = text[len(_PREFIX) :]
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        payload: object = json.loads(raw.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(payload, list) or len(cast("list[object]", payload)) not in (2, 4):
        return None
    fields = cast("list[object]", payload)
    scope, message_id = fields[0], fields[1]
    if scope not in SCOPES or not isinstance(message_id, str):
        return None
    cleaned = clean_message_id(message_id)
    if cleaned is None or cleaned != message_id:
        return None
    if len(fields) == 2:
        return MailRef(scope, cleaned)
    sender, subject = fields[2], fields[3]
    if not isinstance(sender, str) or not isinstance(subject, str):
        return None
    if len(sender) > MAX_REF_SENDER or len(subject) > MAX_REF_SUBJECT:
        return None
    return MailRef(scope, cleaned, sender, subject)
