"""Replying to a message or to one result card (docs/rich-replies.md, task 641).

An owner message may name the message it answers, one item entry in that
message (the tool call that drew it) and, inside the entry, one choice: the
chosen option of a question, or the card's 1-based place in a card list. The
id never names a place in the items array, so a dropped entry shifts nothing.

Everything here is pure: the store checks a target with :func:`target_problem`
in the transaction that admits the message, the API resolves a stored target
with :func:`quoted_item` and :func:`snippet`, and the claim builds the prompt
block with :func:`quote_block`. The quoted words are data whoever wrote them,
so the block fences them with a nonce and breaks any closing tag inside.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from maxd.rich_items import CardImage, CardsItem, MessageItem, PageItem, QuestionItem

#: Characters of the target's text the API returns for the quote inset.
SNIPPET_CHARS = 160
#: Characters of the target's text one prompt quote carries at most.
QUOTE_CHARS = 2000
_CUT_MARK = "\n[…]"
_FENCE = "quoted_message"

ReplyAuthor = Literal["owner", "max", "schedule", "idea"]
QuotedKind = Literal["card", "question", "page"]


@dataclass(frozen=True, slots=True)
class ReplyTarget:
    """What one owner message replies to, as its three columns store it."""

    message_id: str
    item_id: str | None = None
    option_id: str | None = None


@dataclass(frozen=True, slots=True)
class QuotedOption:
    id: str
    label: str


@dataclass(frozen=True, slots=True)
class QuotedItem:
    """The one entry a reply names, reduced to what the quote shows."""

    id: str
    kind: QuotedKind
    title: str | None = None
    subtitle: str | None = None
    price: str | None = None
    original_price: str | None = None
    url: str | None = None
    image: CardImage | None = None
    question: str | None = None
    option: QuotedOption | None = None


#: What the quote header calls each author.
_SENDERS: dict[ReplyAuthor, str] = {
    "owner": "the owner",
    "max": "you (Max)",
    "schedule": "a scheduled or hook run",
    "idea": "an accepted idea's prompt",
}


def author_of(role: str, kind: str | None, origin: str | None) -> ReplyAuthor:
    """Who wrote a message, as a reply's quote names it.

    A scheduled or hook run stores its prompt as a ``user`` turn of kind
    ``scheduled_event``; a hook's turn carries the caller's untrusted
    payload, so it is never the owner's. An accepted idea's chat opens with
    a ``user`` turn of origin ``idea``: Max wrote that prompt, the owner
    only accepted it (found by the recheck of PR #569). Any other ``user``
    message is the owner's, and every other message is Max's.
    """
    if kind == "scheduled_event":
        return "schedule"
    if origin == "idea":
        return "idea"
    return "owner" if role == "user" else "max"


def _card(entry: CardsItem, option_id: str | None) -> QuotedItem | None:
    if option_id is None:
        if len(entry.cards) != 1:
            return None
        place = 1
    elif option_id.isdigit() and 1 <= int(option_id) <= len(entry.cards):
        place = int(option_id)
    else:
        return None
    card = entry.cards[place - 1]
    return QuotedItem(
        id=entry.id,
        kind="card",
        title=card.title,
        subtitle=card.subtitle,
        price=card.price,
        original_price=card.original_price,
        url=card.url,
        image=card.image,
    )


def _question(entry: QuestionItem, option_id: str | None) -> QuotedItem | None:
    chosen = next((option for option in entry.options if option.id == option_id), None)
    if option_id is not None and chosen is None:
        return None
    return QuotedItem(
        id=entry.id,
        kind="question",
        question=entry.question,
        option=QuotedOption(chosen.id, chosen.label) if chosen is not None else None,
    )


def quoted_item(items: Sequence[MessageItem] | None, target: ReplyTarget) -> QuotedItem | None:
    """The entry ``target`` names, or ``None`` when it names none.

    A card list needs the card's place unless it holds exactly one card; a
    question takes an optional chosen option; a page takes no choice.
    """
    if target.item_id is None:
        return None
    entry = next((item for item in items or () if item.id == target.item_id), None)
    if isinstance(entry, CardsItem):
        return _card(entry, target.option_id)
    if isinstance(entry, QuestionItem):
        return _question(entry, target.option_id)
    if isinstance(entry, PageItem) and target.option_id is None:
        return QuotedItem(id=entry.id, kind="page", title=entry.title)
    return None


def target_problem(
    found_in: str | None,
    items: Sequence[MessageItem] | None,
    conversation_id: str,
    target: ReplyTarget,
) -> str | None:
    """Why a new message may not reply to ``target``, or ``None`` when it may.

    ``found_in`` is the target row's conversation, ``None`` when no row has
    that id. A stale chip must not create an orphan, so each case refuses.
    """
    if found_in is None:
        return "The message this replies to does not exist."
    if found_in != conversation_id:
        return "The message this replies to is in another conversation."
    if target.item_id is None:
        return None
    if quoted_item(items, target) is None:
        return "The card or option this replies to does not exist."
    return None


def _one_line(text: str) -> str:
    """``text`` on one line: whitespace runs become one space, Cc and Cf characters go."""
    kept = "".join(
        char if char.isspace() or unicodedata.category(char) not in ("Cc", "Cf") else ""
        for char in text
    )
    return " ".join(kept.split())


def snippet(text: str, limit: int = SNIPPET_CHARS) -> str:
    """The target's text on one line, cut to ``limit`` characters."""
    flat = _one_line(text)
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "…"


def excerpt(text: str, limit: int = QUOTE_CHARS) -> str:
    """At most ``limit`` characters of ``text``, cut on a line boundary."""
    if len(text) <= limit:
        return text
    cut = text[: limit - len(_CUT_MARK)]
    boundary = cut.rfind("\n")
    if boundary > 0:
        cut = cut[:boundary]
    return cut.rstrip() + _CUT_MARK


def _item_lines(item: QuotedItem) -> list[str]:
    fields: list[tuple[str, str | None]]
    if item.kind == "card":
        fields = [
            ("Card", item.title),
            ("Subtitle", item.subtitle),
            ("Price", item.price),
            ("List price", item.original_price),
            ("Link", item.url),
        ]
    elif item.kind == "question":
        chosen = f"{item.option.id}) {item.option.label}" if item.option else None
        fields = [("Question", item.question), ("Chosen option", chosen)]
    else:
        fields = [("Page", item.title)]
    flat = [(label, _one_line(value)) for label, value in fields if value]
    return [f"{label}: {value}" for label, value in flat if value]


def _unclosing(text: str) -> str:
    """``text`` with every closing fence tag broken, so only the fence's own ends it."""
    return re.sub(rf"</(?={_FENCE})", r"<\\/", text, flags=re.IGNORECASE)


def quote_block(author: ReplyAuthor, text: str, item: QuotedItem | None, nonce: str) -> str:
    """The block a reply's prompt carries before the owner's own words."""
    sender = _SENDERS[author]
    lines = [excerpt(text), *(_item_lines(item) if item is not None else [])]
    body = _unclosing("\n".join(line for line in lines if line))
    return (
        f"[The owner is replying to this earlier message from {sender}.]\n"
        f'<{_FENCE} nonce="{nonce}" author="{author}">\n{body}\n</{_FENCE} nonce="{nonce}">'
    )


def deleted_note() -> str:
    """What the prompt says when the message a reply names is gone."""
    return "[The owner is replying to an earlier message that was deleted.]"


def with_quote(block: str, owner_text: str) -> str:
    """The owner's words with the quote block before them."""
    return f"{block}\n\n{owner_text}" if owner_text else block
