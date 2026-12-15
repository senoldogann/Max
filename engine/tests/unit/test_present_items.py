"""Rich replies v1: the present_items tool, its limits and the run ledger."""

import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from maxd.agent.run_context import ConversationTaint, RunActivity, RunContext
from maxd.agent.tools.present import PresentItems
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.net.fetch import FetchAuthorizer
from maxd.providers.base import Done
from maxd.rich_items import ITEMS_SCHEMA, Card, CardImage, CardsItem, decode_items, stored_reply
from maxd.store import ConversationStore, RunStore
from support.gates import FullAutoGate


def _run() -> RunContext:
    return RunContext("run-1", "full_auto", None, "fixture-chat", ConversationTaint(False))


def _card(url: str = "https://shop.example/1") -> dict[str, object]:
    return {"title": "Sony WH-1000XM5", "subtitle": "Sony", "price": "12.999 TL", "url": url}


def _call(run: RunContext, arguments: dict[str, object]) -> ToolResult:
    tool = PresentItems()
    return asyncio.run(tool.call(run, cast(JsonObject, arguments)))


def test_present_items_puts_one_entry_on_the_run() -> None:
    run = _run()
    result = _call(run, {"items": [_card(), _card("https://shop.example/2")]})
    assert result.is_error is False
    assert result.text == "2 cards presented."
    items = run.activity.items()
    assert len(items) == 1
    item = items[0]
    assert isinstance(item, CardsItem)
    assert item.id.startswith("call_")
    assert [card.url for card in item.cards] == [
        "https://shop.example/1",
        "https://shop.example/2",
    ]
    assert "Sony WH-1000XM5" in item.fallback


def test_a_call_takes_one_to_eight_cards() -> None:
    run = _run()
    assert _call(run, {"items": []}).is_error is True
    assert _call(run, {"items": [_card() for _ in range(9)]}).is_error is True
    assert run.activity.items() == ()


def test_a_reply_holds_at_most_twenty_cards() -> None:
    run = _run()
    for _ in range(2):
        assert _call(run, {"items": [_card() for _ in range(8)]}).is_error is False
    assert _call(run, {"items": [_card() for _ in range(8)]}).is_error is True
    assert _call(run, {"items": [_card() for _ in range(4)]}).is_error is False
    assert (
        sum(len(item.cards) for item in run.activity.items() if isinstance(item, CardsItem)) == 20
    )


def test_only_https_card_urls_are_accepted() -> None:
    run = _run()
    result = _call(run, {"items": [_card("http://shop.example/1")]})
    assert result.is_error is True
    assert "https" in result.text
    assert run.activity.items() == ()


class _Pictures:
    """A picture source that names one card's picture, as the engine's does."""

    async def for_cards(
        self, cards: Sequence[tuple[str, str | None]], authorize: FetchAuthorizer
    ) -> list[CardImage | None]:
        assert len(cards) == 2
        assert await authorize(cards[0][0])
        return [CardImage(kind="media", id="a" * 64), None]


def test_resolved_pictures_travel_on_the_stored_cards() -> None:
    """Task 626: a card carries the picture resolved for it, and one without keeps none."""
    run = _run()
    tool = PresentItems(_Pictures(), FullAutoGate())
    result = asyncio.run(
        tool.call(
            run,
            cast(JsonObject, {"items": [_card(), _card("https://shop.example/2")]}),
        )
    )
    assert result.is_error is False
    item = run.activity.items()[0]
    assert isinstance(item, CardsItem)
    assert item.cards[0].image == CardImage(kind="media", id="a" * 64)
    assert item.cards[1].image is None


def test_another_call_in_flight_means_draw_it_from_the_results() -> None:
    activity = RunActivity()
    assert activity.begin() is False
    # A second call arriving while the first is still running is the same
    # model step, so the item tool is refused (the MCP server wires this).
    assert activity.begin() is True
    activity.end()
    activity.end()
    assert activity.begin() is False


def test_the_stored_reply_carries_the_items_and_a_plain_text_fallback() -> None:
    run = _run()
    _call(run, {"items": [_card()]})
    text, items_json, schema = stored_reply("Here is one option.", run.activity.items())
    assert text.startswith("Here is one option.\n\n")
    assert "https://shop.example/1" in text
    assert schema == ITEMS_SCHEMA
    items = decode_items(items_json, schema)
    assert items is not None and items[0].id.startswith("call_")


def test_a_reply_without_items_is_plain_text() -> None:
    text, items_json, schema = stored_reply("Just words.", ())
    assert (text, items_json, schema) == ("Just words.", None, None)


def test_the_reply_path_stores_the_items_with_the_reply(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    conversations = ConversationStore(path)
    conversation = conversations.create_conversation("cards")
    run = RunStore(path).create_run(conversation.id)
    item = CardsItem(
        id="call_abc",
        type="cards",
        fallback="Sony WH-1000XM5 — https://shop.example/1",
        cards=[
            Card(
                title="Sony WH-1000XM5",
                url="https://shop.example/1",
            )
        ],
    )
    stored = json.dumps([item.model_dump(mode="json")])
    assert RunStore(path).finish_existing_run(run, Done(), "One option.", stored, ITEMS_SCHEMA)

    message = conversations.list_messages(conversation.id)[-1]
    assert message.text == "One option."
    assert message.items_schema == ITEMS_SCHEMA
    assert decode_items(message.items_json, message.items_schema) == [item]


def test_a_card_keeps_its_list_price_as_written_and_caps_it() -> None:
    """Task 641: the app strikes ``original_price`` through beside ``price``."""
    run = _run()
    result = _call(run, {"items": [{**_card(), "original_price": "14.999 TL"}]})
    assert result.is_error is False
    item = run.activity.items()[0]
    assert isinstance(item, CardsItem)
    assert item.cards[0].original_price == "14.999 TL"
    assert _call(run, {"items": [{**_card(), "original_price": "x" * 25}]}).is_error is True
