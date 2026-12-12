"""The approval card presentation: one pure mapping per gated tool."""

import pytest

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.presentation import (
    approval_presentation,
    change_fits_card,
    presentation_from_stored,
    presentation_json,
    stored_text_fits_card,
)
from maxd.approvals.types import ApprovalCategory
from maxd.json_types import JsonObject
from maxd.memory.diff import LineChange, LineCounts, line_change


def _rows(tool: str, category: ApprovalCategory, target: ToolTarget) -> dict[str, str]:
    return {d.label: d.value for d in approval_presentation(tool, category, target).details}


def test_browser_act_shows_site_button_and_field_names_only() -> None:
    target = ToolTarget(
        "https://shop.example/checkout?token=secret",
        "click",
        "button",
        "Pay now",
        text="4111 1111 1111 1111",
        fields=("Card number", "Name"),
    )
    card = approval_presentation("browser_act", "payment", target)
    assert card.icon == "browser"
    assert card.title_key == "browser_submit_form"
    assert card.title_args.site == "shop.example"
    assert card.title_args.control == "Pay now"
    rows = {d.label: d for d in card.details}
    assert rows["Site"].value == "shop.example"
    assert rows["Button"].value == "Pay now"
    assert rows["Form fields"].value == "Card number, Name"
    assert rows["Typed text"].sensitive is True
    assert "4111" not in str(card) and "secret" not in str(card)


@pytest.mark.parametrize(
    ("tool", "target", "icon"),
    [
        ("browser_navigate", ToolTarget("https://github.com/x/y", "navigate"), "github"),
        ("browser_look", ToolTarget("https://mail.google.com/", "look"), "mail"),
        (
            "desktop_act",
            ToolTarget("", "click", "button", "Send", app_bundle_id="com.apple.mail"),
            "mail",
        ),
        (
            "desktop_act",
            ToolTarget("", "click", "switch", "Wi-Fi", app_bundle_id="com.apple.systempreferences"),
            "settings",
        ),
        ("desktop_look", ToolTarget("", "look", app_bundle_id="com.apple.finder"), "desktop"),
        ("memory_write", ToolTarget("", "memory_write", name="soul"), "memory"),
        ("memory_append", ToolTarget("", "memory_append", name="memory"), "memory"),
        ("goal_update_progress", ToolTarget("", "goal_update_progress", name="goal-1"), "goal"),
        ("goal_list", ToolTarget("", "goal_list"), "goal"),
        ("unknown_tool", ToolTarget("", "act"), "generic"),
    ],
)
def test_every_gated_tool_maps_to_a_closed_icon(tool: str, target: ToolTarget, icon: str) -> None:
    category: ApprovalCategory = "system_settings" if tool.startswith("memory") else "send"
    card = approval_presentation(tool, category, target)
    assert card.icon == icon
    assert card.title_key != "generic" or tool == "unknown_tool"
    assert card.details[-1].label == "Category"


def test_desktop_and_memory_rows_name_the_app_and_file() -> None:
    assert _rows(
        "desktop_act",
        "send",
        ToolTarget("", "press", "button", "Send", app_bundle_id="com.apple.mail", key="Return"),
    ) == {
        "App": "com.apple.mail",
        "Action": "press",
        "Control": "Send",
        "Key": "Return",
        "Category": "Send",
    }
    rows = _rows("memory_write", "system_settings", ToolTarget("", "memory_write", name="soul"))
    assert rows["File"] == "SOUL.md"


def test_a_memory_append_card_shows_the_text_bounded() -> None:
    target = ToolTarget("", "memory_append", name="memory", text="Likes\n  green tea.")
    rows = _rows("memory_append", "memory", target)
    assert rows["Text"] == "Likes green tea."
    long = _rows("memory_append", "memory", ToolTarget("", "memory_append", text="tea " * 200))
    assert len(long["Text"]) == 280 and long["Text"].endswith("…")


def test_a_whole_file_write_card_shows_a_short_diff() -> None:
    target = ToolTarget(
        "",
        "memory_write",
        name="soul",
        text="# Soul\nBe terse.\nAnswer in Turkish.\n",
        change=line_change(
            "# Soul\nBe chatty.\n\nAnswer in Turkish.\n", "# Soul\nBe terse.\nAnswer in Turkish.\n"
        ),
    )
    card = approval_presentation("memory_write", "system_settings", target)
    rows = {detail.label: detail.value for detail in card.details}
    assert rows["Change"] == "+1 line, -1 line"
    assert rows["Adds"] == "Be terse."
    assert rows["Removes"] == "Be chatty."
    assert all(not detail.sensitive for detail in card.details)
    # The rows survive the store's round trip unchanged.
    assert (
        presentation_from_stored(
            "memory_write", "system_settings", {"presentation": presentation_json(card)}
        )
        == card
    )
    unchanged = ToolTarget(
        "", "memory_write", name="memory", text="a\n", change=line_change("a\n", "a\n")
    )
    assert _rows("memory_write", "memory", unchanged)["Change"] == "No text changes"
    assert "Adds" not in _rows("memory_write", "memory", unchanged)


def test_a_rewrite_too_large_to_compare_shows_only_counts() -> None:
    target = ToolTarget("", "memory_write", name="memory", text="x", change=LineCounts(900, 2))
    rows = _rows("memory_write", "memory", target)
    assert rows["Change"] == "900 lines replaced by 2 lines, too large to compare"
    assert "Adds" not in rows and "Removes" not in rows


def test_a_change_fits_the_card_only_when_every_line_shows_uncut() -> None:
    assert change_fits_card(LineChange(("- Be terse.",), ("- Be chatty.",)))
    assert change_fits_card(LineChange(("x" * 280,), ()))
    assert not change_fits_card(LineChange(("x" * 281,), ()))
    assert not change_fits_card(LineChange((), tuple(f"- line {i}" for i in range(40))))
    assert not change_fits_card(LineCounts(10, 10))


def test_stored_rows_derive_a_card_and_saved_cards_round_trip() -> None:
    legacy: JsonObject = {
        "host": "shop.example",
        "action": "click",
        "role": "button",
        "name": "Pay now",
        "text_length": 4,
        "fields": ["Card number"],
    }
    card = presentation_from_stored("browser_act", "payment", legacy)
    assert card.title_key == "browser_submit_form"
    assert (card.title_args.site, card.title_args.control) == ("shop.example", "Pay now")
    typed = next(d for d in card.details if d.label == "Typed text")
    assert typed.sensitive is True and "4 characters" in typed.value

    saved: JsonObject = {"presentation": presentation_json(card)}
    assert presentation_from_stored("browser_act", "payment", saved) == card
    malformed: JsonObject = {"presentation": {"title": 3, "details": "no"}}
    assert presentation_from_stored("browser_act", "payment", malformed).icon == "browser"

    # A presentation stored with only an engine-worded title (patch 138's
    # first shape) derives a title kind from the stored target instead.
    titled: JsonObject = {
        **legacy,
        "presentation": {
            "title": 'Allow Max to click "Pay now" on shop.example?',
            "icon": "browser",
            "details": [],
        },
    }
    derived = presentation_from_stored("browser_act", "payment", titled)
    assert derived.title_key == "browser_submit_form"
    assert "Allow Max" not in str(derived)


def test_goal_and_schedule_cards_show_each_stored_field() -> None:
    # Review of task 319: each stored field gets its own row, and a
    # field that fits the card is shown whole, no ellipsis.
    title = "T" * 160
    note = "N" * 280
    prompt = "P" * 280
    goal = _rows(
        "goal_create",
        "memory",
        ToolTarget(
            "",
            "goal_create",
            name=title,
            stored=(("Title", title), ("Progress note", note)),
        ),
    )
    assert goal["Title"] == title
    assert goal["Progress note"] == note
    schedule = approval_presentation(
        "schedule_create",
        "memory",
        ToolTarget(
            "",
            "schedule_create",
            name=prompt[:100],
            stored=(("Prompt", prompt), ("When", "cron: 0 9 * * *")),
        ),
    )
    assert schedule.title_key == "schedule_create"
    rows = {d.label: d.value for d in schedule.details}
    assert rows["Prompt"] == prompt
    stored: JsonObject = {"presentation": presentation_json(schedule)}
    read_back = presentation_from_stored("schedule_create", "memory", stored)
    assert {d.label: d.value for d in read_back.details}["Prompt"] == prompt


def test_stored_text_fits_card_only_whole_and_unhidden() -> None:
    assert stored_text_fits_card("x" * 280)
    assert not stored_text_fits_card("x" * 281)
    assert stored_text_fits_card("two  spaces\nand a break")
    # Hidden characters the card would drop: zero-width, a Unicode tag
    # character and a direction override never fit (task 319).
    assert not stored_text_fits_card("pay\u200bnow")
    assert not stored_text_fits_card("pay\U000e0041now")
    assert not stored_text_fits_card("pay\u202enow")
    # The SOUL.md diff rule carries the same hidden-character check.
    assert not change_fits_card(LineChange(("pay\u200bnow",), ()))
    assert change_fits_card(LineChange(("pay now",), ()))


@pytest.mark.parametrize(
    "code_point",
    [
        0x00AD,  # soft hyphen
        0x034F,  # combining grapheme joiner
        0x061C,  # Arabic letter mark
        0x115F,  # Hangul choseong filler
        0x1160,  # Hangul jungseong filler
        0x17B4,  # Khmer inherent aq
        0x17B5,  # Khmer inherent aa
        0x180B,  # Mongolian free variation selector one
        0x180F,  # Mongolian free variation selector four
        0x200B,  # zero-width space
        0x200F,  # right-to-left mark
        0x202A,  # left-to-right embedding
        0x202E,  # right-to-left override
        0x2060,  # word joiner
        0x206F,  # nominal digit shapes
        0x2800,  # Braille pattern blank
        0x3164,  # Hangul filler
        0xFE00,  # variation selector-1
        0xFE0F,  # variation selector-16, the emoji presentation selector
        0xFEFF,  # zero-width no-break space
        0xFFA0,  # halfwidth Hangul filler
        0xFFF0,  # interlinear annotation anchor range start
        0xFFF8,  # interlinear annotation anchor range end
        0x1BCA0,  # shorthand format letter overlap
        0x1BCA3,  # shorthand format up step
        0x1D173,  # musical begin beam
        0x1D17A,  # musical end phrase
        0xE0000,  # language tag range start
        0xE0100,  # variation selector-17
        0xE0FFF,  # tags and variation selectors supplement range end
    ],
)
def test_stored_text_with_a_hidden_character_never_fits_the_card(code_point: int) -> None:
    # Round 2 of task 319: clean_label drops only Unicode category C, so
    # default-ignorable and blank-rendering characters in other
    # categories (variation selectors, Hangul fillers, the blank Braille
    # pattern) passed the card check and could spell a hidden payload.
    assert not stored_text_fits_card(f"pay{chr(code_point)}now")


def test_stored_text_with_a_plain_emoji_fits_the_card() -> None:
    # Only the variation selector is refused, not the emoji itself.
    assert stored_text_fits_card("Owner likes tea \U0001f600")
    assert not stored_text_fits_card("Owner likes tea \u2764\ufe0f")
