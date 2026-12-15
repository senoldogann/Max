"""Task 626 review r1 (HIGH): a card picture goes through the gate.

Found in review: ``present_items`` fetched an attacker image URL even
with Web browsing set to Block, invisible on the card and the steps.
Now every fetched host is checked without prompting: Block and Ask
both present the card with no picture (letter tile) and fetch
nothing, an http picture address is refused, and only an Allow
resolves a picture.
"""

import asyncio
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.present import PresentItems
from maxd.agent.tools.registry import JsonObject
from maxd.approvals.broker import ApprovalBroker
from maxd.net.fetch import FetchAuthorizer
from maxd.rich_items import CardImage, CardsItem
from maxd.store import ConversationStore, initialize_database
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import Choice, PolicyStore


class _Pictures:
    """A picture source that fetches only what authorize allows, as
    the engine's does: the model's image_url, else the card page."""

    def __init__(self) -> None:
        self.fetched: list[str] = []

    async def for_cards(
        self, cards: Sequence[tuple[str, str | None]], authorize: FetchAuthorizer
    ) -> list[CardImage | None]:
        images: list[CardImage | None] = []
        for page, image in cards:
            address = image if image is not None else page
            if await authorize(address):
                self.fetched.append(address)
                images.append(CardImage(kind="media", id="a" * 64))
            else:
                images.append(None)
        return images


def _present(
    tmp_path: Path, choice: Choice | None, card: dict[str, object]
) -> tuple[_Pictures, CardsItem, ApprovalStore]:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    if choice is not None:
        policy = PolicyStore(database)
        policy.patch("web_browsing", choice, policy.read().revision)
    tokens = RunTokens()
    run = RunContext(
        "present-gate-run", "full_auto", None, "fixture-chat", ConversationTaint(False)
    )
    tokens.mint(run)
    conversation = ConversationStore(database).create_conversation("cards")
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            (run.run_id, conversation.id, "running", "2026-12-15T00:00:00+00:00"),
        )
    store = ApprovalStore(database)
    gate = ApprovalGate(ApprovalBroker(store, 30), tokens, PolicyStore(database))
    pictures = _Pictures()
    tool = PresentItems(pictures, gate)
    result = asyncio.run(tool.call(run, cast(JsonObject, {"items": [card]})))
    assert result.is_error is False
    item = run.activity.items()[0]
    assert isinstance(item, CardsItem)
    return pictures, item, store


_CARD: dict[str, object] = {
    "title": "Shoe",
    "url": "https://shop.example/shoe",
    "image_url": "https://cdn.example/shoe.png",
}


@pytest.mark.parametrize("choice", ["block", "ask"])
def test_block_and_ask_fetch_nothing_and_show_no_picture(tmp_path: Path, choice: Choice) -> None:
    pictures, item, store = _present(tmp_path, choice, _CARD)
    assert pictures.fetched == []
    assert item.cards[0].image is None
    # No prompt: an Ask never opens an approval card for a picture.
    assert store.list(("pending", "allowed", "denied", "expired"), 10) == []


def test_allow_resolves_the_picture(tmp_path: Path) -> None:
    pictures, item, _store = _present(tmp_path, None, _CARD)
    assert pictures.fetched == ["https://cdn.example/shoe.png"]
    assert item.cards[0].image == CardImage(kind="media", id="a" * 64)


def test_an_http_image_url_is_never_fetched(tmp_path: Path) -> None:
    card = {**_CARD, "image_url": "http://cdn.example/shoe.png"}
    pictures, item, _store = _present(tmp_path, None, card)
    assert pictures.fetched == []
    assert item.cards[0].image is None


def test_without_a_gate_nothing_is_fetched(tmp_path: Path) -> None:
    """Fail closed: a wiring that forgets the gate loses pictures."""
    run = RunContext(
        "present-gate-run", "full_auto", None, "fixture-chat", ConversationTaint(False)
    )
    pictures = _Pictures()
    tool = PresentItems(pictures)
    result = asyncio.run(tool.call(run, cast(JsonObject, {"items": [_CARD]})))
    assert result.is_error is False
    assert pictures.fetched == []
    item = run.activity.items()[0]
    assert isinstance(item, CardsItem)
    assert item.cards[0].image is None


class _FlippingGate:
    """Allows the first check, refuses every later one: an Allow
    flipped to Block mid-call."""

    def __init__(self) -> None:
        self.checks = 0

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.checks += 1
        return GateDecision(self.checks == 1)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def test_the_gate_is_asked_again_for_the_same_host() -> None:
    """Task 626 review: no per-host authorizer cache, so a mid-call
    Allow-to-Block flip stops the second card on the same host
    instead of reusing the first decision."""
    run = RunContext(
        "present-gate-run", "full_auto", None, "fixture-chat", ConversationTaint(False)
    )
    pictures = _Pictures()
    gate = _FlippingGate()
    tool = PresentItems(pictures, gate)
    result = asyncio.run(tool.call(run, cast(JsonObject, {"items": [_CARD, _CARD]})))
    assert result.is_error is False
    assert gate.checks == 2
    assert pictures.fetched == ["https://cdn.example/shoe.png"]
    item = run.activity.items()[0]
    assert isinstance(item, CardsItem)
    assert item.cards[0].image is not None
    assert item.cards[1].image is None
