"""Typed items stored with an assistant message (docs/rich-replies.md, v1).

One JSON array per message holds result cards today and a question later. The
entry ``id`` is the id of the tool call that produced it, never the array
index, so a card drawn live and the stored card are the same entry.

The stored array is untrusted input on every read: a row written by another
build, or edited by hand, must never break the transcript. Every decoder here
drops what it cannot read and returns nothing rather than raising.
"""

import json
from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from maxd.response_model import ResponseModel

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
    fallback: str = Field(default="", max_length=8192)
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
    fallback: str = Field(default="", max_length=8192)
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
    fallback: str = Field(default="", max_length=8192)
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    html: str = Field(min_length=1, max_length=65_536)


#: Every item type a message may carry. A new type joins this union, and its
#: ``type`` literal is what the app and the OpenAPI schema discriminate on.
MessageItem = Annotated[CardsItem | QuestionItem | PageItem, Field(discriminator="type")]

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
        items = _ITEMS.validate_python(payload)
    except ValidationError:
        return None
    return items or None


def encode_items(items: list[MessageItem]) -> str | None:
    """Serialize an array for storage, or ``None`` for an empty one."""
    if not items:
        return None
    return json.dumps([item.model_dump(mode="json") for item in items], ensure_ascii=False)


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
    if len(items_json.encode("utf-8")) + len(text.encode("utf-8")) <= 64 * 1024:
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
