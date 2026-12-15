"""Rich replies v1: the typed items envelope and its store round trip."""

import json
from pathlib import Path

from maxd.rich_items import (
    ITEMS_SCHEMA,
    Card,
    CardsItem,
    card_fallback_lines,
    clamp_items_size,
    decode_items,
    encode_items,
    mail_draft_item,
    mail_reply_item,
)
from maxd.store import ConversationStore


def _entry() -> CardsItem:
    return CardsItem(
        id="call_01H8wr",
        type="cards",
        fallback="Sony WH-1000XM5 — Sony · 4.7 ★ — 12.999 TL — https://shop.example/1",
        cards=[
            Card(
                title="Sony WH-1000XM5",
                subtitle="Sony · 4.7 ★",
                price="12.999 TL",
                url="https://shop.example/1",
            )
        ],
    )


def test_envelope_round_trip_keeps_the_tool_call_id() -> None:
    entry = _entry()
    stored = encode_items([entry])
    assert stored is not None
    assert decode_items(stored, ITEMS_SCHEMA) == [entry]


def test_a_newer_or_missing_envelope_reads_as_no_items() -> None:
    stored = encode_items([_entry()])
    assert decode_items(stored, 2) is None
    assert decode_items(None, ITEMS_SCHEMA) is None
    assert decode_items("", None) is None
    assert decode_items("not json", ITEMS_SCHEMA) is None
    assert decode_items(json.dumps({"items": []}), ITEMS_SCHEMA) is None
    assert decode_items(json.dumps([{"type": "cards"}]), ITEMS_SCHEMA) is None


def test_the_fallback_is_one_plain_line_per_card() -> None:
    lines = card_fallback_lines(_entry().cards)
    assert lines == "Sony WH-1000XM5 — Sony · 4.7 ★ — 12.999 TL — https://shop.example/1"


def test_items_are_dropped_before_the_text_over_the_size_cap() -> None:
    stored = encode_items([_entry()])
    assert stored is not None
    assert clamp_items_size(stored, "short") == stored
    assert clamp_items_size(stored, "x" * (64 * 1024)) is None


def test_items_round_trip_through_the_store(tmp_path: Path) -> None:
    store = ConversationStore(tmp_path / "maxd.sqlite3")
    conversation = store.create_conversation("rich")
    stored = encode_items([_entry()])
    assert stored is not None
    store.add_message(conversation.id, "user", "find headphones")
    store.add_message(
        conversation.id,
        "assistant",
        "Here are three.",
        items_json=stored,
        items_schema=ITEMS_SCHEMA,
    )

    messages = store.list_messages(conversation.id)
    assert messages[0].items_json is None
    assert messages[0].items_schema is None
    assert messages[1].items_json == stored
    assert messages[1].items_schema == ITEMS_SCHEMA
    assert decode_items(messages[1].items_json, messages[1].items_schema) == [_entry()]


def test_mail_card_fields_escape_invisible_and_bidi_characters() -> None:
    """review-522-r2, finding 3: ``_bounded`` only collapsed whitespace, so a
    U+202E in a reply's sender or subject reordered the SwiftUI card."""
    draft = mail_draft_item(
        "call_1", "SUBJ\u202eTXET", ["boss@corp\u202em.com"], "Body\u200b", "d@x"
    )
    assert draft.subject == "SUBJ\\u202eTXET"
    assert draft.to == ["boss@corp\\u202em.com"]
    assert "\\u200b" in draft.preview
    reply = mail_reply_item("call_2", "Eve <eve\u200bx.co>", "Re: \u202eLunch", "r@y")
    assert reply.sender == "Eve <eve\\u200bx.co>"
    assert reply.subject == "Re: \\u202eLunch"
