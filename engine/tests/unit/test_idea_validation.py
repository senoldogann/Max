"""Model-written suggestions are validated as an entire batch."""

import json

import pytest
from pydantic import ValidationError

from maxd.ideas.models import ChatIdea, ScheduleIdea, parse_ideas

IDEAS = [
    {"kind": "chat", "title": "Plan tea", "why": "You host tea.", "prompt": "Make a shopping list"},
    {
        "kind": "schedule",
        "title": "Check the plan",
        "why": "The week fills up quickly.",
        "prompt": "Summarize what is due",
        "cron": "0 9 * * 1",
    },
    {"kind": "chat", "title": "Çay 🫖", "why": "Senin hedefin.", "prompt": "Notları özetle"},
]


def test_parse_exact_json_and_keep_the_discriminated_kind() -> None:
    ideas = parse_ideas(json.dumps(IDEAS))
    assert len(ideas) == 3
    assert isinstance(ideas[0], ChatIdea)
    assert isinstance(ideas[1], ScheduleIdea)
    assert ideas[1].cron == "0 9 * * 1"
    assert ideas[2].title == "Çay 🫖"


@pytest.mark.parametrize(
    "change",
    [
        {"title": "x" * 61},
        {"why": "x" * 201},
        {"why": "Line one\nLine two"},
        {"prompt": "   "},
        {"kind": "never"},
        {"approval_mode": "full_auto"},
        {"cron": "not cron"},
    ],
)
def test_one_bad_suggestion_rejects_the_entire_batch(change: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        parse_ideas(json.dumps([IDEAS[0], IDEAS[1] | change, IDEAS[2]]))


def test_rejects_prose_markdown_and_too_few_ideas() -> None:
    raw = json.dumps(IDEAS)
    for invalid in [f"Here are your ideas: {raw}", f"```json\n{raw}\n```", "[]"]:
        with pytest.raises(ValidationError):
            parse_ideas(invalid)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("🫖", "🫖"),
        ("🇹🇷", "🇹🇷"),
        ("👍🏽", "👍🏽"),
        ("👨‍👩‍👧‍👦", "👨‍👩‍👧‍👦"),
        ("1️⃣", "1️⃣"),
        ("❤️", "❤️"),
        (
            "🏴󠁧󠁢󠁥󠁮󠁧󠁿",  # England
            "🏴󠁧󠁢󠁥󠁮󠁧󠁿",
        ),
        ("", None),
        ("a", None),
        ("7", None),
        ("❤", None),
        ("🏽", None),
        ("🇹", None),
        ("🇦🇦", None),
        ("🫖👍", None),
        ("🫖‍👍", None),
        ("🫖‍", None),
        (" 🫖 ", None),
        ("🫖" * 100, None),
        (42, None),
        (["🫖"], None),
        ({"emoji": "🫖"}, None),
        (None, None),
    ],
)
def test_optional_emoji_keeps_only_one_fully_qualified_glyph(
    value: object, expected: str | None
) -> None:
    """Task 908: invalid decoration must not discard an otherwise valid ideas batch."""
    ideas = parse_ideas(json.dumps([IDEAS[0] | {"emoji": value}, *IDEAS[1:]]))
    assert [idea.emoji for idea in ideas] == [expected, None, None]
