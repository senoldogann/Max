"""Typed items stored with an assistant message (docs/rich-replies.md, v1).

One JSON array per message holds result cards today and a question later. The
entry ``id`` is the id of the tool call that produced it, never the array
index, so a card drawn live and the stored card are the same entry.

The stored array is untrusted input on every read: a row written by another
build, or edited by hand, must never break the transcript. Every decoder here
drops what it cannot read and returns nothing rather than raising.
"""

import json
import unicodedata
from collections.abc import Sequence
from typing import Annotated, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from maxd.response_model import ResponseModel
from maxd.rich_office import OfficeFileItem

#: The version of the envelope shape. It changes only when a field meaning
#: changes; a new item type or an optional field does not bump it.
ITEMS_SCHEMA = 1

#: One reply stores at most this many cards across calls.
MAX_CARDS = 20
#: One ``present_items`` call carries at most this many cards.
MAX_CARDS_PER_CALL = 8

MAX_TITLE = 120
MAX_SUBTITLE = 160
MAX_PRICE = 24
MAX_URL = 2048
#: The plain line one item adds to the reply text.
MAX_FALLBACK = 8192

#: A stored reply keeps its items as JSON and its text in at most this many
#: UTF-8 bytes together; past it the items are dropped (task 762).
STORED_REPLY_MAX_BYTES = 64 * 1024
#: What the reply's own words keep of that cap. The items a run presents,
#: their JSON and their plain lines, share the rest, checked when presented,
#: so a tool never acknowledges an item the stored reply would drop.
REPLY_WORDS_RESERVE_BYTES = 12 * 1024
ITEMS_MAX_BYTES = STORED_REPLY_MAX_BYTES - REPLY_WORDS_RESERVE_BYTES

MAX_QUESTION = 200
MAX_OPTION_LABEL = 60
MAX_OPTION_DESCRIPTION = 120
#: A question carries 2 to 4 answers; four matches the Mac's 1 to 4 keys.
MAX_OPTIONS = 4


class SkillProposalCard(BaseModel):
    """Pending review reference, independent of the legacy reply items envelope.

    The dedicated owner-device review route resolves this id to exact plain
    text and digest. No model-supplied content is part of the chat projection.
    """

    model_config = ConfigDict(extra="forbid")

    proposal_id: str = Field(min_length=1, max_length=128)


class CardImage(BaseModel):
    """The engine's copy of a card image, fetched under the network guard."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["media"]
    id: str


class Card(ResponseModel):
    """One result card. A tap opens its detail sheet; links open inside the app."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=MAX_TITLE)
    subtitle: str = Field(default="", max_length=MAX_SUBTITLE)
    price: str = Field(default="", max_length=MAX_PRICE)
    #: The list price before a discount, kept as written; the app strikes it
    #: through beside ``price`` (task 641). Empty when there is none.
    original_price: str = Field(default="", max_length=MAX_PRICE)
    url: str = Field(min_length=1, max_length=MAX_URL)
    image: CardImage | None = None


class CardsItem(ResponseModel):
    """One entry of the stored array: a list of result cards."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    type: Literal["cards"]
    fallback: str = Field(default="", max_length=MAX_FALLBACK)
    cards: list[Card] = Field(min_length=1, max_length=MAX_CARDS)


class QuestionOption(ResponseModel):
    """One answer of a question. ``id`` is the number the owner taps."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=1, pattern=r"^[1-4]$")
    label: str = Field(min_length=1, max_length=MAX_OPTION_LABEL)
    description: str = Field(default="", max_length=MAX_OPTION_DESCRIPTION)


class QuestionItem(ResponseModel):
    """One entry of the stored array: a question with 2 to 4 answers."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    type: Literal["question"]
    fallback: str = Field(default="", max_length=MAX_FALLBACK)
    question: str = Field(min_length=1, max_length=MAX_QUESTION)
    options: list[QuestionOption] = Field(min_length=2, max_length=MAX_OPTIONS)


class PageItem(ResponseModel):
    """One entry of the stored array: a workspace page shown whole (task 559).

    ``html`` is the page with the files it names written in and its sandbox
    policy at the top; the app shows it in a sandboxed web view that loads
    nothing else. It is built by ``present_page``, never from page text.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    type: Literal["page"]
    fallback: str = Field(default="", max_length=MAX_FALLBACK)
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    html: str = Field(min_length=1, max_length=65_536)


MAX_MAIL_SUBJECT = 200
MAX_MAIL_ADDRESS = 320
MAX_MAIL_RECIPIENTS = 20
MAX_MAIL_PREVIEW = 280
MAX_MAIL_SENDER = 200
MAX_MESSAGE_RECIPIENT = 240
MAX_MESSAGE_PREVIEW = 280
MESSAGE_DRAFT_TEXT = "Draft message saved, not sent."

#: RFC 5322 caps a header line at 998 characters.
MAX_MAIL_MESSAGE_ID = 998
#: A reply notice's text and fallback: no word of the reply itself.
MAIL_REPLY_TEXT = "A reply to your draft arrived in Mail."
#: A reply draft's text and fallback: its subject ("Re: ...") and
#: recipients are the stranger's, read back from Mail, and the message
#: text reaches the model in later turns (review-522-r4).
MAIL_REPLY_DRAFT_TEXT = "Reply draft saved in Mail."


class MailDraftItem(ResponseModel):
    """One entry of the stored array: a draft Max saved in Apple Mail (task 612).

    The draft sits in the owner's own Drafts; Max never sends it. The app
    opens it in Mail by ``message_id`` (``message://<id>``), or opens Mail
    when the id is unknown. ``preview`` is the start of Max's own text.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    type: Literal["mail_draft"]
    fallback: str = Field(default="", max_length=MAX_FALLBACK)
    subject: str = Field(default="", max_length=MAX_MAIL_SUBJECT)
    to: list[Annotated[str, Field(max_length=MAX_MAIL_ADDRESS)]] = Field(
        default_factory=list[str], max_length=MAX_MAIL_RECIPIENTS
    )
    preview: str = Field(default="", max_length=MAX_MAIL_PREVIEW)
    message_id: str | None = Field(default=None, min_length=1, max_length=MAX_MAIL_MESSAGE_ID)


class MessageDraftItem(ResponseModel):
    """One entry of the stored array: an iMessage draft Max saved (task 866).

    The card shows the recipient and the start of Max's own text. ``to``
    is a list holding the one recipient: every shipped app decodes the
    ``to`` key of any item as a list of strings, as ``mail_draft`` sends
    it, so a string there failed the whole history (task 883).
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    type: Literal["message_draft"]
    fallback: str = Field(default="", max_length=MAX_FALLBACK)
    to: list[Annotated[str, Field(max_length=MAX_MESSAGE_RECIPIENT)]] = Field(
        default_factory=list[str], max_length=1
    )
    preview: str = Field(default="", max_length=MAX_MESSAGE_PREVIEW)


class MailReplyItem(ResponseModel):
    """One entry of the stored array: a reply to a draft Max saved (task 612).

    Posted into the chat that drafted it; the app opens the reply in Mail.
    ``sender`` and ``subject`` are the reply's own header words, bounded.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    type: Literal["mail_reply"]
    fallback: str = Field(default="", max_length=MAX_FALLBACK)
    sender: str = Field(default="", max_length=MAX_MAIL_SENDER)
    subject: str = Field(default="", max_length=MAX_MAIL_SUBJECT)
    message_id: str = Field(min_length=1, max_length=MAX_MAIL_MESSAGE_ID)


#: Every item type a message may carry. A new type joins this union, and its
#: ``type`` literal is what the app and the OpenAPI schema discriminate on.
MessageItem = Annotated[
    CardsItem
    | QuestionItem
    | PageItem
    | MailDraftItem
    | MailReplyItem
    | MessageDraftItem
    | OfficeFileItem,
    Field(discriminator="type"),
]

_ITEMS: TypeAdapter[list[MessageItem]] = TypeAdapter(list[MessageItem])


def decode_items(items_json: str | None, items_schema: int | None) -> list[MessageItem] | None:
    """Read a stored array, or ``None`` when it is absent or unreadable.

    ``items_schema`` is checked, not repaired: an array written by a newer
    envelope stays unread and the app draws the ``text`` fallback.
    """
    if items_json is None or not items_json.strip():
        return None
    if items_schema != ITEMS_SCHEMA:
        return None
    try:
        payload = json.loads(items_json)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, list):
        return None
    try:
        entries = cast(list[object], payload)
        items = _ITEMS.validate_python([_listed_recipient(entry) for entry in entries])
    except ValidationError:
        return None
    return items or None


def _listed_recipient(entry: object) -> object:
    """A ``message_draft`` entry stored with ``to`` as a string, read as a list.

    Main stored that shape for a few hours before task 883; reading it as
    a one-recipient list keeps those rows' cards instead of dropping them.
    """
    if not isinstance(entry, dict):
        return entry
    fields = cast(dict[str, object], entry)
    recipient = fields.get("to")
    if fields.get("type") != "message_draft" or not isinstance(recipient, str):
        return fields
    return {**fields, "to": [recipient] if recipient else []}


def encode_items(items: list[MessageItem]) -> str | None:
    """Serialize an array for storage, or ``None`` for an empty one."""
    if not items:
        return None
    return json.dumps([item.model_dump(mode="json") for item in items], ensure_ascii=False)


def items_bytes(items: Sequence[MessageItem]) -> int:
    """What ``items`` take of a stored reply: their JSON plus their plain lines."""
    lines = "\n\n".join(item.fallback for item in items if item.fallback)
    encoded = encode_items(list(items)) or ""
    return len(encoded.encode("utf-8")) + len(lines.encode("utf-8"))


def items_overflow(presented: Sequence[MessageItem], item: MessageItem) -> int:
    """How many bytes ``item`` with what the run presented passes the items
    budget by; zero or less when it fits (task 762)."""
    return items_bytes([*presented, item]) - ITEMS_MAX_BYTES


def card_fallback_lines(cards: list[Card]) -> str:
    """One plain line per card, for ``text`` and for an app that has no cards."""
    lines: list[str] = []
    for card in cards:
        parts = [card.title]
        if card.subtitle:
            parts.append(card.subtitle)
        if card.price:
            parts.append(card.price)
        parts.append(card.url)
        lines.append(" — ".join(parts))
    return "\n".join(lines)


def clamp_items_size(items_json: str, text: str) -> str | None:
    """Keep the stored reply under the 64 KB cap, dropping the items first."""
    if len(items_json.encode("utf-8")) + len(text.encode("utf-8")) <= STORED_REPLY_MAX_BYTES:
        return items_json
    return None


def stored_reply(reply: str, items: Sequence[MessageItem]) -> tuple[str, str | None, int | None]:
    """The reply text plus the items as JSON, as the message row keeps them.

    An old app, search and Voice read ``text`` only, so every card adds one
    plain line there. The items travel beside it; over the 64 KB cap the text
    wins and the items are dropped, because the text already says it all.
    """
    if not items:
        return reply, None, None
    lines = "\n".join(item.fallback for item in items if item.fallback)
    text = f"{reply}\n\n{lines}" if reply else lines
    encoded = clamp_items_size(encode_items(list(items)) or "", text)
    if not encoded:
        return text, None, None
    return text, encoded, ITEMS_SCHEMA


def question_fallback(question: str, options: list[QuestionOption]) -> str:
    """The question and its numbered answers, for ``text`` and a reader with no card."""
    choices = " ".join(f"{option.id}) {option.label}" for option in options)
    return f"{question} {choices}" if choices else question


def question_item(tool_call_id: str, question: str, options: list[QuestionOption]) -> QuestionItem:
    """Build the stored entry for one question."""
    return QuestionItem(
        id=tool_call_id,
        type="question",
        fallback=question_fallback(question, options),
        question=question,
        options=options,
    )


def cards_item(tool_call_id: str, cards: list[Card]) -> CardsItem:
    """Build the stored entry for one card list."""
    return CardsItem(
        id=tool_call_id,
        type="cards",
        fallback=card_fallback_lines(cards),
        cards=cards,
    )


def page_item(tool_call_id: str, title: str, html: str) -> PageItem:
    """Build the stored entry for one shown page."""
    return PageItem(
        id=tool_call_id,
        type="page",
        fallback=title,
        title=title,
        html=html,
    )


def _bounded(text: str, limit: int) -> str:
    """One card value, bounded: invisible and bidi characters read as
    ``\\uNNNN`` escapes, so a stranger's subject or sender cannot reorder
    the card, then whitespace collapses and the value is cut (review-522-r2,
    finding 3)."""
    shown = "".join(
        f"\\u{ord(char):04x}" if unicodedata.category(char)[0] == "C" else char for char in text
    )
    flat = " ".join(shown.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def mail_draft_fallback(subject: str, to: Sequence[str]) -> str:
    """The plain line a reader with no mail card shows for a draft."""
    recipients = ", ".join(to)
    head = f"Draft in Mail: {subject or '(no subject)'}"
    return f"{head} — to {recipients}" if recipients else head


def mail_draft_item(
    tool_call_id: str,
    subject: str,
    to: Sequence[str],
    body: str,
    message_id: str | None,
    *,
    reply: bool = False,
) -> MailDraftItem:
    """Build the stored entry for one saved draft.

    A reply's fallback is fixed words: its subject and recipients came
    from the stranger's mail, so they stay in the card's fields.
    """
    clean_subject = _bounded(subject, MAX_MAIL_SUBJECT)
    recipients = [_bounded(address, MAX_MAIL_ADDRESS) for address in to[:MAX_MAIL_RECIPIENTS]]
    return MailDraftItem(
        id=tool_call_id,
        type="mail_draft",
        fallback=(
            MAIL_REPLY_DRAFT_TEXT if reply else mail_draft_fallback(clean_subject, recipients)
        ),
        subject=clean_subject,
        to=recipients,
        preview=_bounded(body, MAX_MAIL_PREVIEW),
        message_id=message_id,
    )


def message_draft_item(draft_id: str, to: str, text: str) -> MessageDraftItem:
    """Build the stored entry for one saved message draft."""
    return MessageDraftItem(
        id=draft_id,
        type="message_draft",
        fallback=MESSAGE_DRAFT_TEXT,
        to=[_bounded(to, MAX_MESSAGE_RECIPIENT)],
        preview=_bounded(text, MAX_MESSAGE_PREVIEW),
    )


def mail_reply_item(item_id: str, sender: str, subject: str, message_id: str) -> MailReplyItem:
    """Build the stored entry for one routed reply.

    The fallback is fixed words: the sender and subject are a stranger's,
    so they stay in the card's fields (review-522-r1).
    """
    clean_sender = _bounded(sender, MAX_MAIL_SENDER)
    clean_subject = _bounded(subject, MAX_MAIL_SUBJECT)
    return MailReplyItem(
        id=item_id,
        type="mail_reply",
        fallback=MAIL_REPLY_TEXT,
        sender=clean_sender,
        subject=clean_subject,
        message_id=message_id,
    )
