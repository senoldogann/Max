"""The resolved ``reply_to`` a message carries in the transcript (task 641).

The target is in the same chat (admission refuses any other), so it resolves
from the rows the transcript read already loaded: no join and no extra query.
An app that never loaded the original still draws the quote from this.
"""

from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, Field

from maxd.reply_to import QuotedItem, QuotedKind, ReplyAuthor, author_of, quoted_item, snippet
from maxd.rich_items import CardImage, decode_items
from maxd.store.conversations import Message


def _absent(value: object) -> bool:
    return value is None


class ReplyOptionOut(BaseModel):
    """The chosen option of a question a reply names."""

    id: str
    label: str


class ReplyItemOut(BaseModel):
    """The one card, question or page a reply names; each field only where it applies."""

    id: str
    type: QuotedKind
    title: str | None = Field(default=None, exclude_if=_absent)
    subtitle: str | None = Field(default=None, exclude_if=_absent)
    price: str | None = Field(default=None, exclude_if=_absent)
    original_price: str | None = Field(default=None, exclude_if=_absent)
    url: str | None = Field(default=None, exclude_if=_absent)
    image: CardImage | None = Field(default=None, exclude_if=_absent)
    question: str | None = Field(default=None, exclude_if=_absent)
    option: ReplyOptionOut | None = Field(default=None, exclude_if=_absent)


class ReplyToOut(BaseModel):
    """What a message replies to, resolved; ``deleted`` when the target is gone."""

    message_id: str
    author: ReplyAuthor | None = Field(default=None, exclude_if=_absent)
    snippet: str | None = Field(default=None, exclude_if=_absent)
    item: ReplyItemOut | None = Field(default=None, exclude_if=_absent)
    deleted: Literal[True] | None = Field(default=None, exclude_if=_absent)


def _item_out(item: QuotedItem) -> ReplyItemOut:
    return ReplyItemOut(
        id=item.id,
        type=item.kind,
        title=item.title,
        subtitle=item.subtitle,
        price=item.price,
        original_price=item.original_price,
        url=item.url,
        image=item.image,
        question=item.question,
        option=ReplyOptionOut(id=item.option.id, label=item.option.label) if item.option else None,
    )


def reply_out(message: Message, by_id: Mapping[str, Message]) -> ReplyToOut | None:
    """``message``'s resolved target, or ``None`` when it is not a reply."""
    target = message.reply_to
    if target is None:
        return None
    original = by_id.get(target.message_id)
    if original is None:
        return ReplyToOut(message_id=target.message_id, deleted=True)
    item = quoted_item(decode_items(original.items_json, original.items_schema), target)
    return ReplyToOut(
        message_id=original.id,
        author=author_of(original.role, original.kind, original.origin),
        snippet=snippet(original.text),
        item=_item_out(item) if item is not None else None,
    )
