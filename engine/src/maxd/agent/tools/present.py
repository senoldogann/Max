"""Result cards: the ``present_items`` tool (docs/rich-replies.md, v1)."""

from secrets import token_hex
from typing import cast
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.rich_items import (
    MAX_CARDS,
    MAX_CARDS_PER_CALL,
    MAX_PRICE,
    MAX_SUBTITLE,
    MAX_TITLE,
    MAX_URL,
    Card,
    CardsItem,
    cards_item,
)

DESCRIPTION = (
    "Show research results as cards inside the reply: image, title, source or store, price and "
    "a link. Use it for a list of results instead of repeating the links in prose. Call it only "
    "after the results are in hand: if another tool call is still running in the same step, the "
    "call is refused. One call carries 1 to 8 cards; a reply holds at most 20. Set "
    "original_price only for a discount: the list price, struck through beside price."
)


class _CardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=MAX_TITLE)
    subtitle: str = Field(default="", max_length=MAX_SUBTITLE)
    price: str = Field(default="", max_length=MAX_PRICE)
    #: The list price before a discount, as written; omit it without one.
    original_price: str = Field(default="", max_length=MAX_PRICE)
    url: str = Field(min_length=1, max_length=MAX_URL)
    #: Accepted now and dropped in v1: the media cache lands in v1.1, and a
    #: card without an image draws a letter tile until then.
    image_url: str | None = Field(default=None, max_length=MAX_URL)


class _PresentItems(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[_CardIn] = Field(min_length=1, max_length=MAX_CARDS_PER_CALL)


def _present_spec() -> ToolSpec:
    return ToolSpec(
        "present_items", DESCRIPTION, cast(JsonObject, _PresentItems.model_json_schema())
    )


def _https(url: str) -> bool:
    """Cards open in the browser, so a card URL is absolute ``https`` only."""
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.netloc) and "@" not in parts.netloc


def _card(payload: _CardIn) -> Card:
    return Card(
        title=payload.title,
        subtitle=payload.subtitle,
        price=payload.price,
        original_price=payload.original_price,
        url=payload.url,
        # v1 ships without the media cache, so no card carries an image id yet.
        image=None,
    )


class PresentItems:
    """The typed tool that puts result cards on the run's reply."""

    def registry(self) -> ToolRegistry:
        return ToolRegistry(((_present_spec(), self.call),))

    async def call(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            payload = _PresentItems.model_validate(arguments)
        except ValidationError:
            return ToolResult("Cards need a title, an https url, and 1 to 8 items per call.", True)
        bad = next((card for card in payload.items if not _https(card.url)), None)
        if bad is not None:
            return ToolResult(f"A card url must be absolute https, not {bad.url[:64]!r}.", True)
        shown = sum(len(item.cards) for item in run.activity.items() if isinstance(item, CardsItem))
        if shown + len(payload.items) > MAX_CARDS:
            return ToolResult("A reply holds at most 20 cards.", True)
        cards = [_card(card) for card in payload.items]
        # The id is the entry's identity for the app: the live card and the
        # stored card carry this one, never a position in the array.
        run.activity.add(cards_item(f"call_{token_hex(8)}", cards))
        return ToolResult(f"{len(cards)} cards presented.", False)
