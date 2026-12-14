"""Result cards: the ``present_items`` tool (docs/rich-replies.md, v1)."""

from collections.abc import Sequence
from secrets import token_hex
from typing import Protocol, cast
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
    CardImage,
    CardsItem,
    cards_item,
)

DESCRIPTION = (
    "Show research results as cards inside the reply: image, title, source or store, price and "
    "a link. Use it for a list of results instead of repeating the links in prose. Call it only "
    "after the results are in hand: if another tool call is still running in the same step, the "
    "call is refused. One call carries 1 to 8 cards; a reply holds at most 20. When a page shows "
    "a product picture address, pass it as image_url; otherwise Max finds the page's own picture."
)


class CardPictureSource(Protocol):
    """Where a card's picture comes from: :class:`maxd.media.pictures.CardPictures`."""

    async def for_cards(
        self, cards: Sequence[tuple[str, str | None]]
    ) -> list[CardImage | None]: ...


class _CardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=MAX_TITLE)
    subtitle: str = Field(default="", max_length=MAX_SUBTITLE)
    price: str = Field(default="", max_length=MAX_PRICE)
    url: str = Field(min_length=1, max_length=MAX_URL)
    #: The page's own picture address, when the model has it; otherwise the
    #: card's page is read for one (task 626).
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


def _card(payload: _CardIn, image: CardImage | None) -> Card:
    return Card(
        title=payload.title,
        subtitle=payload.subtitle,
        price=payload.price,
        url=payload.url,
        image=image,
    )


class PresentItems:
    """The typed tool that puts result cards on the run's reply."""

    def __init__(self, pictures: CardPictureSource | None = None) -> None:
        self._pictures = pictures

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
        cards = await self._cards(payload.items)
        # The id is the entry's identity for the app: the live card and the
        # stored card carry this one, never a position in the array.
        run.activity.add(cards_item(f"call_{token_hex(8)}", cards))
        return ToolResult(f"{len(cards)} cards presented.", False)

    async def _cards(self, items: list[_CardIn]) -> list[Card]:
        """The cards with their pictures; all of them resolve under one budget."""
        if self._pictures is None:
            return [_card(item, None) for item in items]
        try:
            images = await self._pictures.for_cards([(item.url, item.image_url) for item in items])
            return [_card(item, image) for item, image in zip(items, images, strict=True)]
        except Exception:
            # A picture is a nicety: the cards present without one rather
            # than failing the reply.
            return [_card(item, None) for item in items]
