"""Result cards: the ``present_items`` tool (docs/rich-replies.md, v1).

A card's picture is fetched only over https and only when the
permission gate allows that host, checked without prompting (task 626
review): under a Web browsing Block or Ask, or for an http address,
the card presents with no picture instead of fetching invisibly.
"""

from collections.abc import Sequence
from secrets import token_hex
from typing import Protocol, cast
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget, refusal_off_loop
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.net.fetch import FetchAuthorizer
from maxd.rich_items import (
    MAX_CARDS,
    MAX_CARDS_PER_CALL,
    MAX_FALLBACK,
    MAX_PRICE,
    MAX_SUBTITLE,
    MAX_TITLE,
    MAX_URL,
    Card,
    CardImage,
    CardsItem,
    MessageItem,
    card_fallback_lines,
    cards_item,
    items_overflow,
)

DESCRIPTION = (
    "Show research results as cards inside the reply: image, title, source or store, price and "
    "a link. Use it for a list of results instead of repeating the links in prose. Call it only "
    "after the results are in hand: if another tool call is still running in the same step, the "
    "call is refused. One call carries 1 to 8 cards; a reply holds at most 20. When a page shows "
    "a product picture address, pass it as image_url; otherwise Max finds the page's own picture. "
    "Set original_price only for a discount: the list price, struck through beside price."
)


class CardPictureSource(Protocol):
    """Where a card's picture comes from: :class:`maxd.media.pictures.CardPictures`."""

    async def for_cards(
        self, cards: Sequence[tuple[str, str | None]], authorize: FetchAuthorizer
    ) -> list[CardImage | None]: ...


class _CardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=MAX_TITLE)
    subtitle: str = Field(default="", max_length=MAX_SUBTITLE)
    price: str = Field(default="", max_length=MAX_PRICE)
    #: The list price before a discount, as written; omit it without one.
    original_price: str = Field(default="", max_length=MAX_PRICE)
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
        original_price=payload.original_price,
        url=payload.url,
        image=image,
    )


def _budget_refusal(presented: Sequence[MessageItem], cards: list[Card]) -> str | None:
    """Why ``cards`` cannot join the reply, or ``None`` when they fit (task 762).

    Their plain lines must fit one item's fallback, and the item must fit
    what the stored reply can still hold, or it would be dropped there.
    """
    lines = len(card_fallback_lines(cards))
    if lines > MAX_FALLBACK:
        return (
            f"Not shown: these cards' plain lines take {lines} characters, past the "
            f"{MAX_FALLBACK} one call holds. Send fewer cards per call or shorter links."
        )
    over = items_overflow(presented, cards_item("call_budget", cards))
    if over > 0:
        return (
            f"Not shown: these cards are {over} bytes past what this reply can still hold. "
            "Send fewer cards or shorter links, or name the rest in the reply text."
        )
    return None


class PresentItems:
    """The typed tool that puts result cards on the run's reply.

    ``gate`` decides, per host and without prompting, whether a card's
    page or picture may be fetched; without a gate nothing is fetched
    (fail closed), so a wiring that forgets it loses pictures, never
    the permission check.
    """

    def __init__(self, pictures: CardPictureSource | None = None, gate: Gate | None = None) -> None:
        self._pictures = pictures
        self._gate = gate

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
        refusal = _budget_refusal(
            run.activity.items(), [_card(item, None) for item in payload.items]
        )
        if refusal is not None:
            return ToolResult(refusal, True)
        cards = await self._cards(run, payload.items)
        # Pictures add a little, and other items may have joined while they
        # were fetched: checked again so nothing acknowledged is dropped.
        refusal = _budget_refusal(run.activity.items(), cards)
        if refusal is not None:
            return ToolResult(refusal, True)
        # The id is the entry's identity for the app: the live card and the
        # stored card carry this one, never a position in the array.
        run.activity.add(cards_item(f"call_{token_hex(8)}", cards))
        return ToolResult(f"{len(cards)} cards presented.", False)

    async def _cards(self, run: RunContext, items: list[_CardIn]) -> list[Card]:
        """The cards with their pictures; all of them resolve under one budget."""
        if self._pictures is None:
            return [_card(item, None) for item in items]
        try:
            images = await self._pictures.for_cards(
                [(item.url, item.image_url) for item in items], self._authorizer(run)
            )
            return [_card(item, image) for item, image in zip(items, images, strict=True)]
        except Exception:
            # A picture is a nicety: the cards present without one rather
            # than failing the reply.
            return [_card(item, None) for item in items]

    def _authorizer(self, run: RunContext) -> FetchAuthorizer:
        """Whether one address may be fetched for a card picture.

        Https only (an http picture address is refused, never
        upgraded), and the gate must allow the host: the check never
        prompts, so a Block or an Ask both answer no and the card
        shows without a picture. The gate is asked on every call,
        with no per-host cache: an Allow flipped to Block mid-call,
        or racing concurrent cards, must not reuse the first
        decision for a host (task 626 review).
        """

        async def authorize(url: str) -> bool:
            if not _https(url) or self._gate is None:
                return False
            decision = await self._gate.check(run, "present_items", ToolTarget(url, "look"))
            return await refusal_off_loop(decision, "Not fetched.") is None

        return authorize
